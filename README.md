# MU Exam Assistant — Agentic RAG over Mumbai University past papers

An assistant for Mumbai University **Sem-4 Computer Engineering** (Rev-2019 C-scheme)
past papers in **DBMS, AOA and OS** (May 2022 – May 2025). It answers three kinds of
questions with three different tools:

| You ask | Example | Answered by |
|---|---|---|
| **Counting** | "Which DBMS module carries the most marks?" "Most repeated AOA questions?" | **SQL** over Postgres (exact numbers) |
| **Meaning** | "10 mark numericals on page replacement from 2024" | **Retrieval pipeline**: metadata filters → hybrid search (pgvector + Postgres full-text, fused with RRF) → cross-encoder rerank |
| **Explain / solve** | "Explain 2PL for 5 marks" | **LLM**, answer sized to marks, grounded in similar past questions, labelled AI-generated |

Plus a **mock-paper generator** (MU pattern, weighted by how often questions repeat) and a
**study planner** (days left × module weightage), in a **React** web app backed by a
**FastAPI** server.

## Architecture

```mermaid
flowchart LR
    subgraph P1[Phase 1: data pipeline]
        A[PDFs<br/>scanned + watermarked] -->|page images| B[split_questions.py<br/>vision LLM → JSON<br/>+ regex validation]
        B --> C[tag_questions.py<br/>module/topic/type<br/>closed syllabus list]
        C --> D[review_questions.py<br/>sanity checks +<br/>human corrections]
    end
    subgraph P2[Phase 2: Postgres + pgvector]
        D --> E[(questions)]
        E -->|fastembed bge-small| F[embeddings]
        F -->|cosine > 0.85<br/>+ LLM confirm + human| G[(question_groups)]
    end
    subgraph P4[Phase 4: LangGraph agent]
        R{router<br/>LLM → Route JSON} -->|count| T1[topic_stats<br/>most_repeated]
        R -->|search| T2[retrieval pipeline]
        R -->|explain| T3[answer generator]
        R -->|chat| T4[chat]
        T1 --> W[respond<br/>uses ONLY tool data]
        T2 --> W
    end
    E --> T1
    E --> T2
    UI[React app<br/>browser] -->|JSON over HTTP| API[FastAPI<br/>src/api.py]
    API -->|/api/chat| R
    API -->|/api/search| T2
    API -->|/api/stats, mock paper, plan| T1
```

## Retrieval pipeline

[`src/retrieval.py`](src/retrieval.py) turns a typed query into ranked past questions in four stages:

```mermaid
flowchart LR
    Q["10 mark numericals on<br/>page replacement from 2024"] --> F[1. parse filters<br/>rules, no LLM]
    F -->|"marks=10, type=numerical, year=2024<br/>text: page replacement"| H[2. hybrid candidates<br/>vector top 20 + full-text top 20<br/>filters applied INSIDE the SQL<br/>fused with RRF]
    H --> X[3. rerank<br/>cross-encoder reads query + question<br/>together, with abbreviations expanded]
    X --> G[4. cut-offs<br/>best < 0.01 → nothing found<br/>others < 0.0005 → dropped]
```

| Stage | Why it is there |
|---|---|
| Metadata filters | "2024", "december", "10 marks", "numericals", "module 3", subject names are read from the query and applied in SQL *before* ranking, so a filter can never leave you with 0 of your top 5. Filters picked in the UI or by the agent override parsed ones. |
| Hybrid search | Embeddings match meaning ("locking protocol" ≈ "2PL") but miss exact tokens; full-text matches exact tokens ("BCNF"). Reciprocal Rank Fusion merges the two ranked lists by rank, so their scores don't need to be comparable. Full-text uses OR between words; AND (the default) made most natural queries match nothing. |
| Rerank | A cross-encoder (`Xenova/ms-marco-MiniLM-L-6-v2`, local) scores each (query, question) pair jointly: much more accurate than comparing two vectors, too slow for all rows, so it only reranks the ~20–40 candidates. A small glossary expands exam abbreviations (2PL, DBA, TLB, KMP…) the model doesn't know. |
| Cut-offs | Topics never asked ("B+ tree indexing") return nothing instead of five random questions. |

**Measured** with [`src/eval_retrieval.py`](src/eval_retrieval.py) on 44 hand-labelled queries
([`eval/retrieval_queries.json`](eval/retrieval_queries.json)): 40 answerable, 4 about topics never asked.

| Setup | Hit@1 | Recall@5 | MRR | Precision@10 | Unasked → empty | ms/query |
|---|---|---|---|---|---|---|
| Old `hybrid_search` (before) | 0.90 | 0.84 | 0.92 | 0.30 | 0% | 35 |
| Vector only | 0.83 | 0.76 | 0.87 | 0.29 | 0% | 29 |
| Hybrid (RRF) | 0.90 | 0.84 | 0.93 | 0.31 | 0% | ~30 |
| + metadata filters | 0.98 | 0.91 | 0.99 | 0.32 | 0% | 21 |
| + rerank (no cut-offs) | **1.00** | **0.98** | **1.00** | 0.33 | 0% | 760 |
| **Shipped** (+ cut-offs) | **1.00** | 0.94 | **1.00** | **0.80** | **100%** | 1110 |

Choices backed by the eval: MiniLM-L-6 over L-12 (same quality, half the time) and over
`BAAI/bge-reranker-base` (lower recall, ~17 s/query on a laptop CPU); one strict cut-off on the
*best* match plus a very low one on the rest (a single strict per-result cut-off dropped relevant,
differently-worded questions). Caveat: labels and thresholds come from the same queries, so absolute
numbers are optimistic; the comparison between setups is fair.

## Key design decisions

- **Vision LLM instead of regex for extraction.** `inspect_pdf.py` showed 4 of 5 DBMS papers are
  scans (no or garbage text layer) and the 5th is scrambled by a diagonal watermark. Regex needs
  clean text; a vision LLM reads the images. Regex is still used — to **validate** the LLM output
  (`q_no`, marks) and to parse metadata from file names.
- **Page-by-page transcription with continuation merging.** Groq's free tier caps output at
  ~1000 tokens/request. Each page is transcribed separately; text continuing a question from the
  previous page is marked `cont` and glued back in code, so a question is never split.
- **One record per sub-question; every occurrence kept.** Repeats are linked through
  `group_id → question_groups`, so "how often was this asked" is a `COUNT`, not a guess.
- **Closed module/topic lists for tagging.** Free-text tags would split one topic into many
  spellings and break the counts. Tags are validated; invalid ones are retried once, then flagged.
- **Human corrections live in their own file** (`data/review/<subject>_corrections.json`), so
  re-running the pipeline never wipes manual fixes.
- **Postgres + pgvector in one database**: filters, joins, counts and vector search in one query.
- **Rules, not an LLM, for query filters**: instant, free, testable, and they never invent a filter.
  The agent's router still fills in what rules can't (e.g. the subject from the concept: "semaphore" → OS).
- **An API between the UI and the Python code**: the browser can't run Python and must never see
  the database password or Groq key. FastAPI validates every request from type hints and documents
  it at `/docs`. In production it also serves the built React app: one container, no CORS.
- **A router agent, not free tool-calling**: counts must come from SQL, and a fixed set of routes
  is measurable (`eval.py`).

## Tech stack

| Part | Technology |
|---|---|
| Reading scanned pages | `qwen/qwen3.8-27b` on Groq |
| Tagging, routing, answers | `openai/gpt-oss-120b` on Groq |
| Embeddings | `BAAI/bge-small-en-v1.5` via fastembed (local) |
| Reranker | `Xenova/ms-marco-MiniLM-L-6-v2` cross-encoder via fastembed (local) |
| Database | PostgreSQL 17 + pgvector in Docker |
| Agent | LangGraph + LangChain |
| Backend API | FastAPI + Uvicorn |
| Frontend | React 19 + TypeScript, built with Vite; `react-markdown` for chat replies |
| Deployment | Docker Compose: database + one app container (API + built frontend) |

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in GROQ_API_KEY and POSTGRES_PASSWORD; use the same
                                # password in DATABASE_URL
docker compose up -d db         # Postgres + pgvector on localhost:5433
cd frontend && npm install && cd ..   # React app dependencies (Node 20+)
```

Models (~200 MB) download on first use into `.cache/fastembed/` (git-ignored).

## Pipeline (per subject: dbms / aoa / os)

```bash
python src/inspect_pdf.py data/raw/dbms/<file>.pdf   # is it text or scanned?
python src/split_questions.py dbms                   # -> data/processed/dbms_split.json
python src/tag_questions.py dbms                     # -> data/processed/dbms_tagged.json
python src/review_questions.py dbms                  # -> dbms_review.csv + dbms_final.json
python src/load_questions.py dbms                    # -> Postgres
python src/embed_questions.py                        # local embeddings
python src/build_groups.py dbms                      # repeated-question groups
```

## Use it

**Web app, development** (two terminals; the React dev server forwards `/api` to FastAPI):

```bash
uvicorn api:app --app-dir src --reload --port 8000   # API  (docs: localhost:8000/docs)
cd frontend && npm run dev                            # UI   -> http://localhost:5173
```

**Web app, production-style** (one command, everything in containers):

```bash
docker compose up -d --build    # -> http://localhost:8000
```

**Command line**:

```bash
python src/retrieval.py "2024 deadlock questions in DBMS"   # see every pipeline stage
python src/chat.py                       # terminal chat with the agent
python src/mock_paper.py dbms --seed 7   # mock paper
python src/study_planner.py dbms 10      # 10-day plan
python src/answer.py dbms 5 "Explain ACID properties"
```

## Tests and evaluation

```bash
pytest                          # unit tests (no LLM) + tests against the database
python src/eval_retrieval.py    # retrieval quality per stage (table above)
python src/eval.py              # agent: 25 queries, route accuracy, correctness (uses Groq)
cd frontend && npm run lint && npm run build   # frontend checks + type-check
```

## Files and their roles

**Data pipeline** (run in this order)

| File | Role | Reads → writes |
|---|---|---|
| `src/inspect_pdf.py` | Checks whether a PDF has usable text (diagnostic only) | PDF → terminal |
| `src/split_questions.py` | Reads page images with a vision LLM; one record per sub-question | `data/raw/` → `*_split.json` |
| `src/tag_questions.py` | Adds module, topic, subtopic and type; validates them | `*_split.json` + syllabus → `*_tagged.json` |
| `src/review_questions.py` | Runs sanity checks and applies human corrections | `*_tagged.json` + corrections → `*_final.json`, `*_review.csv` |
| `src/load_questions.py` | Creates the schema and upserts questions | `*_final.json` → Postgres |
| `src/embed_questions.py` | Computes missing embeddings locally | Postgres → Postgres |
| `src/build_groups.py` | Finds repeated questions and groups them | Postgres → Postgres + `*_duplicate_pairs.json` |

**Shared helpers**

| File | Role |
|---|---|
| `src/llm.py` | Groq client, model names, rate limiting, JSON parsing |
| `src/db.py` | Database connection, schema setup, embedding model |
| `src/list_models.py` | Lists the Groq models your API key can use (setup check only) |

**Assistant**

| File | Role |
|---|---|
| `src/retrieval.py` | The retrieval pipeline: filters → hybrid → rerank → cut-offs |
| `src/tools.py` | Statistics functions (SQL); also the old search functions, kept as the eval baseline |
| `src/agent.py` | LangGraph router agent with conversation memory |
| `src/api.py` | FastAPI backend: JSON endpoints for the React app; serves the built app |
| `src/answer.py` | Generates answers sized to marks |
| `src/mock_paper.py` | Generates mock papers weighted by question frequency |
| `src/study_planner.py` | Builds a day-by-day study plan |
| `src/chat.py` | Terminal chat |
| `src/toy_graph.py` | Minimal LangGraph example for learning; not used by the app |

**Tests and evaluation**

| File | Role |
|---|---|
| `tests/test_split.py` | File-name parsing, marks inference, page-break merging |
| `tests/test_tagging.py` | Tag validation |
| `tests/test_tools.py` | Tools against the real database (skipped if it isn't loaded) |
| `tests/test_retrieval.py` | Query parsing, glossary, SQL safety; pipeline behaviour on the database |
| `src/eval.py` | Runs the agent on the evaluation set and scores it |
| `eval/queries.json`, `eval/results.json` | The 25 agent test queries; the latest scores |
| `src/eval_retrieval.py` | Scores every retrieval stage and sweeps the cut-off thresholds |
| `eval/retrieval_queries.json`, `eval/retrieval_results.json` | 44 labelled search queries; the latest scores |

**Frontend** (`frontend/`, React + TypeScript)

| File | Role |
|---|---|
| `src/api.ts` | Every backend call and the TypeScript types of its JSON |
| `src/App.tsx` | Layout, sidebar, page switching via the URL hash (`#search`) |
| `src/pages/Chat.tsx` | Chat with the agent; shows the route taken and source questions |
| `src/pages/Search.tsx` | Search with filter menus; shows detected filters, timings, scores and ranks |
| `src/pages/Insights.tsx` | Weightage bars and most-repeated questions (SQL) |
| `src/pages/MockPaper.tsx`, `src/pages/StudyPlan.tsx` | Mock paper and study plan |
| `src/components/` | `QuestionCard` (one past question), `SubjectPicker` |
| `src/index.css` | All styles; light and dark mode |
| `vite.config.ts` | Dev server; forwards `/api` to FastAPI |

**Data and configuration**

| Path | Role |
|---|---|
| `data/raw/<subject>/` | Original PDFs, never edited |
| `data/syllabus/<subject>.json` | Allowed modules and topics |
| `data/processed/` | Generated files, including cached LLM replies in `llm_cache/` |
| `data/review/` | Human decisions: corrections and duplicate-pair overrides |
| `sql/schema.sql` | Tables and indexes |
| `docker-compose.yml` | Postgres + pgvector container, and the app container |
| `Dockerfile`, `.dockerignore` | Builds the app image: Node builds the frontend, then a Python image runs the API |
| `.env` / `.env.example` | Secrets (git-ignored) / template without secrets |
| `requirements.txt`, `pytest.ini` | Python dependencies; test settings |
| `CLAUDE.md`, `EXPLAINED.md` | Notes for the AI coding assistant; code walkthrough |

## Database schema

Defined in [`sql/schema.sql`](sql/schema.sql). One group has many questions: a question asked in four
papers is four `questions` rows sharing one `group_id`.

```mermaid
erDiagram
    question_groups ||--o{ questions : "groups repeats of"
    question_groups {
        serial id PK
        text subject
        text canonical_text "latest wording"
    }
    questions {
        text id PK "e.g. dbms_2024_may_Q3a"
        int group_id FK "null until grouped"
        text subject "dbms, aoa or os"
        int year
        text session "may or december"
        text q_no "e.g. Q3a"
        real marks
        boolean marks_inferred "marks not printed"
        boolean is_or_option "an OR alternative"
        text group_instruction "e.g. Attempt any FOUR"
        boolean has_diagram
        text text "question wording"
        text module
        text topic
        text subtopic
        text type "theory, numerical, diagram, compare"
        text source_file "original PDF"
        int page
        vector embedding "384 numbers"
        tsvector tsv "generated, for full-text search"
    }
```

| Index on `questions` | Type | Speeds up |
|---|---|---|
| `subject` | B-tree | Filtering by subject |
| `(subject, module)` | B-tree | Filtering by module |
| `group_id` | B-tree | Counting repeats |
| `tsv` | GIN | Full-text search |
| `embedding` | HNSW (cosine) | Similarity search |

## Limitations

- Syllabus module lists in `data/syllabus/` are drafts and should be checked against the
  official MU syllabus.
- The vision model can misread graphs and diagrams; their descriptions carry a warning.
- Generated answers are not checked against a textbook; they are labelled as AI-generated.
- 17 papers is a small sample: "most repeated" reflects these papers only.
- The reranker is a small English model; the abbreviation glossary is hand-maintained.
- Reranking costs ~1 s per search on a laptop CPU.
- Chat memory is in-process: it is lost when the server restarts, and it only works with one
  server process. A real deployment would store it in Postgres (LangGraph's Postgres checkpointer).
- No user accounts or rate limiting: anyone who can reach the server can use your Groq quota.
