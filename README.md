# MU Exam Assistant — Agentic RAG over Mumbai University past papers

An assistant for Mumbai University **Sem-4 Computer Engineering** (Rev-2019 C-scheme)
past papers in **DBMS, AOA and OS** (May 2022 – May 2025). It answers three kinds of
questions with three different tools:

| You ask | Example | Answered by |
|---|---|---|
| **Counting** | "Which DBMS module carries the most marks?" "Most repeated AOA questions?" | **SQL** over Postgres (exact numbers) |
| **Meaning** | "Show past questions on deadlock" | **Hybrid search**: pgvector similarity + Postgres full-text, fused with RRF |
| **Explain / solve** | "Explain 2PL for 5 marks" | **LLM**, answer sized to marks, grounded in similar past questions, labelled AI-generated |

Plus a **mock-paper generator** (MU pattern, weighted by how often questions repeat) and a
**study planner** (days left × module weightage).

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
        R -->|search| T2[hybrid_search]
        R -->|explain| T3[answer generator]
        R -->|chat| T4[chat]
        T1 --> W[respond<br/>uses ONLY tool data]
        T2 --> W
    end
    E --> T1
    E --> T2
    UI[Streamlit app] --> R
```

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
- **A router agent, not free tool-calling**: counts must come from SQL, and a fixed set of routes
  is measurable (`eval.py`).

## Tech stack

| Part | Technology |
|---|---|
| Reading scanned pages | `qwen/qwen3.8-27b` on Groq |
| Tagging, routing, answers | `openai/gpt-oss-120b` on Groq |
| Embeddings | `BAAI/bge-small-en-v1.5` via fastembed (local) |
| Database | PostgreSQL 17 + pgvector in Docker |
| Agent | LangGraph + LangChain |
| Web app | Streamlit |

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in GROQ_API_KEY and POSTGRES_PASSWORD; use the same
                                # password in DATABASE_URL
docker compose up -d            # Postgres + pgvector on localhost:5433
```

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

```bash
python src/chat.py                       # terminal chat with the agent
streamlit run src/app.py                 # web UI
python src/mock_paper.py dbms --seed 7   # mock paper
python src/study_planner.py dbms 10      # 10-day plan
python src/answer.py dbms 5 "Explain ACID properties"
```

## Tests and evaluation

```bash
pytest                 # unit tests (no LLM) + tool tests against the database
python src/eval.py     # 25 queries: route accuracy, field accuracy, correctness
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
| `src/tools.py` | Search and statistics functions (SQL and vectors, no LLM) |
| `src/agent.py` | LangGraph router agent with conversation memory |
| `src/answer.py` | Generates answers sized to marks |
| `src/mock_paper.py` | Generates mock papers weighted by question frequency |
| `src/study_planner.py` | Builds a day-by-day study plan |
| `src/app.py` | Streamlit web app |
| `src/chat.py` | Terminal chat |
| `src/toy_graph.py` | Minimal LangGraph example for learning; not used by the app |

**Tests and evaluation**

| File | Role |
|---|---|
| `tests/test_split.py` | File-name parsing, marks inference, page-break merging |
| `tests/test_tagging.py` | Tag validation |
| `tests/test_tools.py` | Tools against the real database (skipped if it isn't loaded) |
| `src/eval.py` | Runs the agent on the evaluation set and scores it |
| `eval/queries.json`, `eval/results.json` | The 25 test queries; the latest scores |

**Data and configuration**

| Path | Role |
|---|---|
| `data/raw/<subject>/` | Original PDFs, never edited |
| `data/syllabus/<subject>.json` | Allowed modules and topics |
| `data/processed/` | Generated files, including cached LLM replies in `llm_cache/` |
| `data/review/` | Human decisions: corrections and duplicate-pair overrides |
| `sql/schema.sql` | Tables and indexes |
| `docker-compose.yml` | Postgres + pgvector container |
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
