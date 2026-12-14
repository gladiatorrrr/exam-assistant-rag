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
- The Streamlit UI from this phase was later replaced by React + FastAPI (Phase 8).

## Phase 8: Better retrieval, and a real web app

### `src/retrieval.py`: filters → hybrid → rerank → cut-offs
- **`parse_query`** reads filters the user *typed* ("2024", "december", "10 marks", "numericals",
  "module 3", "DBMS") with regexes, removes them from the search text, and leaves filler words out.
  Subject words stay in the text: removing "database" from "responsibilities of the database
  administrator" broke that search (found by the eval).
- **`where_clause`** turns filters into SQL with `%(name)s` parameters. Filters run *inside* both
  searches, before ranking.
- **`hybrid_candidates`**: one SQL query with two CTEs (vector top 20, full-text top 20), joined
  with `FULL OUTER JOIN` so a question found by only one list is kept. RRF score = Σ 1/(60 + rank).
  Full-text swaps `&` for `|` in the tsquery: with AND, "deadlock wait die" needs all three words.
- **`rerank`**: a **bi-encoder** (our embeddings) encodes query and question *separately*, so
  vectors can be precomputed: fast but rough. A **cross-encoder** reads them *together* (attention
  across both): accurate but must run per pair at query time. So we shortlist with the fast one and
  rerank ~20–40 with the slow one. Output logit → sigmoid → 0..1.
- **`expand`** (glossary): papers say "2PL", students say "two phase locking"; the small model can't
  link them. We append the long form on both sides. The eval found this.
- **Two cut-offs**: best score < 0.01 → "nothing found" (unasked topics scored ≤ 0.0006, real
  ones ≥ 0.3). Other rows < 0.0005 → dropped. One strict per-row cut-off lost relevant rows.

### `src/eval_retrieval.py`
- Hit@1, Recall@5, MRR, Precision@10, and "unasked → empty", for each stage separately, so each
  stage's gain is measured, not assumed. It also compares 3 rerankers and sweeps thresholds.
- The bigger model (bge-reranker-base, 1 GB) was *worse* here and 20× slower: measure, don't assume.

### `src/api.py`: FastAPI
- The browser can't run Python and must not see secrets, so React sends JSON over HTTP.
- Pydantic request models (`SearchRequest`, ...) validate input: bad input gets a 422 before our code
  runs. Free docs at `/docs`.
- `lifespan` loads the models at startup, so the first user doesn't wait. Plain `def` endpoints run
  in a thread pool because our DB/model code blocks.
- In production it serves `frontend/dist` too: one server, one origin, no CORS.

### `frontend/`: React + TypeScript (Vite)
- **Components** are functions returning JSX; **state** (`useState`) re-renders when it changes;
  **effects** (`useEffect`) fetch data when inputs change (Insights reloads when subject changes).
- `api.ts` is the only file that calls `fetch`; its TypeScript types mirror the API's JSON, so a
  typo like `q.rerankScore` is a build error, not a blank screen.
- In development Vite proxies `/api` to port 8000 (`vite.config.ts`).
- Chat keeps only the `thread_id`; the conversation memory lives in the LangGraph checkpointer.

### `Dockerfile` + `docker-compose.yml`
- **Multi-stage build**: a Node image builds the React app; only `dist/` is copied into the Python
  image. Models are downloaded at build time; the app runs as a non-root user; a healthcheck calls
  `/api/health`.
- Inside Compose, the app reaches the database at `db:5432` (service name, internal port), not
  `localhost:5433`. Secrets come from `.env` at run time, never baked into the image.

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
- Retrieval labels and thresholds were tuned on the same 44 queries; the glossary is hand-written.
- Chat memory lives in one server process and is lost on restart. There are no accounts or rate limits.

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
eval set inflates the score • document weaknesses

**Phase 8:** filter inside the query, before ranking • bi-encoder shortlists, cross-encoder reranks •
measure each stage separately • one threshold can't decide both "anything?" and "which ones?" •
an API keeps secrets on the server • multi-stage Docker builds keep images small
