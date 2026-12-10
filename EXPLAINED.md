# How this project works

Read in order. Each section: what the file does, the ideas to know, and what an interviewer may ask.
Try explaining the **Ask yourself** answers aloud before moving on.

**The project in 30 seconds:** scanned exam PDFs are read by a vision LLM into JSON, checked by code,
tagged with syllabus topics, and stored in Postgres with embeddings. A LangGraph agent decides whether
a question needs *counting* (SQL), *searching* (vectors + keywords) or *explaining* (LLM).

---

## Phase 1: Data

### `src/llm.py`: the only file that sets up our LLM calls
- `SETTINGS` holds each model's limits. Qwen reads images; gpt-oss does text. Each has its own daily quota.
- `_wait_for_rate_limit` / `_record_usage`: after a call that used half a minute's tokens, wait half a
  minute. This *avoids* error 429 rather than reacting to it.
- `chat_json`: JSON mode guarantees valid *syntax*, not correct *content*. That is why we validate later.
- `image_to_data_url`: requests are text, so image bytes are encoded as text with **base64**.

### `src/split_questions.py`: PDF to one record per sub-question
1. `parse_filename`: regex extracts year, session and subject.

   | Piece | Meaning |
   |---|---|
   | `\d{4}` | exactly 4 digits |
   | `(?P<year>...)` | a *named group*: read it later as `match["year"]` |
   | `(may\|december)` | either word |
   | `[a-z-]+?` | letters/hyphens, as few as possible (*lazy*) |

2. `transcribe_page`: sends one page image, plus the previous page for context.
3. `build_records`: glues on text that continues from the previous page, works out missing marks
   ("any FOUR", 20 marks -> 5 each), and rejects invalid records.
- **Cache:** each page's reply is saved in `llm_cache/`, so fixing our code costs no new LLM calls.

**Ask yourself:** Why not regex for splitting? *The PDFs are scans: there is no clean text to match.*

### `src/tag_questions.py`: add module, topic, type
- The prompt contains a **closed list** of topics. With free choice, "Normalization" and "Normal Forms"
  would be counted separately.
- `check_tag` validates each tag. On failure: one retry that includes the error, then `needs_review`.

### `src/review_questions.py`: your corrections
- Generated files get overwritten on a re-run, so fixes live in `data/review/*_corrections.json`.
- `sanity_checks` uses domain knowledge (each MU question is 20 marks). It caught a wrong-marks bug.

---

## Phase 2: Database

### `docker-compose.yml`
- **Image** = template; **container** = running copy. **Port** `5433:5432` = your machine : container.
- **Volume** `pgdata` keeps the data when the container is deleted.

### `sql/schema.sql`
- `questions` has one row per occurrence; `question_groups` links repeats through a **foreign key**.
- `VECTOR(384)` stores an embedding. `tsv` is a **generated column** for keyword search.
- Indexes: **HNSW** for fast approximate vector search, **GIN** for words.

### `src/load_questions.py`
- **Upsert** (`ON CONFLICT DO UPDATE`): re-running updates rows instead of duplicating them.

### `src/db.py`, `src/embed_questions.py`
- An **embedding** is 384 numbers representing meaning. Similar meaning = similar direction, measured
  with **cosine similarity**. It runs locally because Groq has no embedding model.

### `src/build_groups.py`: find repeated questions
1. SQL self-join finds pairs with similarity >= 0.85. 2. The LLM confirms. 3. You can override.
4. **Union-find** merges: if A=B and B=C, then A, B, C are one group.

**Ask yourself:** Why not trust similarity alone? *"Conflict serializability" and "view
serializability" score high but are different questions.*

---

## Phase 3: Tools (`src/tools.py`)
- `topic_stats`, `most_repeated`: `GROUP BY` queries. Exact, unlike an LLM's counting.
- `search_questions`: vector search with a minimum similarity.
- `hybrid_search`: combines vector and keyword rankings with **Reciprocal Rank Fusion**: each list adds
  `1 / (60 + rank)`. Ranks are used because the two kinds of score aren't comparable.
- Values are passed as `%(name)s` parameters, never pasted into SQL, to prevent **SQL injection**.

---

## Phase 4: Agent

### `src/toy_graph.py`: run this first
**State** = shared dict. **Node** = function that updates it. **Conditional edge** = picks the next node.

### `src/agent.py`
- `Route` (Pydantic) is the router's allowed output. The router decides; it does not answer.
- `respond` is instructed to use only the tool's data.
- **Memory:** `InMemorySaver` stores messages per `thread_id`. It is lost when the program stops.
- The module guard: the router once invented a module filter and hid the right answers, so code now
  removes any module the user didn't mention.

**Ask yourself:** What makes it *agentic*? *An LLM chooses the path at run time; it isn't fixed.*
**Be honest about:** it makes one routing decision. It does not loop or plan several steps.

---

## Phase 6: Features
- `src/answer.py`: word count set by marks; labelled AI-generated.
- `src/mock_paper.py`: weighted random draw, where weight = times asked. Same seed = same paper.
- `src/study_planner.py`: splits days by marks share. **Largest remainder** makes the days add up.

## Phase 7: Evaluation and UI
- `tests/`: check our *code* (same result every time). `src/eval.py`: measures the *agent* (LLMs vary).
- First run 20/25. After fixing three agent bugs and two faulty test cases: 24/25.
  Because the fixes used these same 25 queries, this score is optimistic; new queries would be fairer.
- `src/app.py`: Streamlit re-runs the whole file on each click, so chat is kept in `st.session_state`.

---

## Bugs worth telling an interviewer about
1. **A question vanished at a page break.** The model skipped it as "continuation". Fix: transcribe
   everything, merge in code.
2. **A unit test found lost text.** Continuations without marks were rejected.
3. **The vision model invented graph edges** (AOA May 2024 Q5a). Valid JSON, wrong content. Validation
   can't catch this, so diagrams carry a warning.
4. **Rate limits shaped the design:** page-by-page requests, caching, two models.

## Known weaknesses
- Syllabus lists are drafts. Most transcriptions and tags have not been checked by a person.
- Diagram descriptions are unreliable. Generated answers are not checked against a textbook.
- The LLM is inconsistent on duplicates, so some repeats are under-counted.

---

## Bullets for NOTES.md

**Phase 1:** PDFs may have no text layer • vision LLMs replace OCR + regex here • JSON mode checks
syntax, not truth • closed lists keep counts correct • keep human fixes separate from generated files

**Phase 2:** containers vs images • volumes keep data • upsert makes loading repeatable • embeddings turn
meaning into numbers • foreign keys link repeats without deleting occurrences

**Phase 3:** count with SQL, not LLMs • cosine similarity finds meaning • keyword search finds exact terms
• RRF merges rankings • parameters prevent SQL injection

**Phase 4:** state, nodes, edges • the router decides, tools do the work • Pydantic validates LLM output
• thread_id gives memory • guard LLM output in code

**Phase 5:** the same scripts run any subject • only the syllabus list changes • paper patterns vary by year
• cache expensive calls • warnings need human judgement

**Phase 6:** prompt controls answer length • label AI content • weighted random sampling • seeds make
randomness repeatable • not everything needs an LLM

**Phase 7:** tests check code, evals measure behaviour • check whether the test is wrong too • tuning on the
eval set inflates the score • Streamlit re-runs top to bottom • document weaknesses
