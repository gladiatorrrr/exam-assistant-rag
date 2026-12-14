# MU Exam Assistant — Project Notes for Claude

## Learning goal (most important)
This is a learning project: an AGENTIC RAG assistant for Mumbai University exam
papers. My MAIN goal is to UNDERSTAND everything, not just finish. I must be able
to explain every command, file and line of code in an interview.

## Teaching rules (follow strictly, every step)
1. Do ONE step at a time. After each step, STOP and wait for me to say "next".
2. Before any code, explain WHAT we're building and WHY, in simple English.
3. Keep code changes small; explain new code line by line.
4. Let me type and run commands myself; tell me what output to expect.
   (If I explicitly say "you do it" / "create it", you may run it — still explain.)
5. When an error happens, explain what it means before fixing it.
6. After each step, ask me 1–2 questions to check I understood.
7. If I ask "why", explain the concept and the alternatives we didn't choose.
8. Never add libraries or features I didn't ask for. Add libraries only when
   a step needs them, and explain why.
9. At the end of each phase, give me 5 bullets for NOTES.md and let me write
   the git commit message myself.
10. Before an LLM step, ask me which LLM API I have. Before tagging a subject,
    ask me for its MU syllabus module list (help me write it if I don't have it).

## Data
- Subjects: DBMS, AOA, OS — BE Computer Engineering, Sem 4, Rev-2019 C-scheme.
- PDFs live in `data/raw/dbms/` (5), `data/raw/aoa/` (6), `data/raw/os/` (6).
- Real file names (kept as downloaded, raw data is never edited/renamed):
  `be_computer-engineering_semester-4_<year>_<may|december>_<subject-slug>rev-2019-c-scheme.pdf`
  where subject-slug is `database-management-system`, `analysis-of-algorithm`
  or `operating-system`. Parse metadata from THIS pattern.

## Key design decisions (already decided — explain them when we reach them)
- One record per SUB-QUESTION (Q1a, Q1b...). Never split one question;
  tables/data stay with their question. "OR" options = separate records, same q_no.
- Metadata per question: subject, year, session, q_no, marks, text,
  module, topic, subtopic, type (theory/numerical/diagram/compare).
- PostgreSQL + pgvector (Docker image `pgvector/pgvector`), so SQL filters,
  joins, counting and vector search live in ONE database.
- Repeated questions: store EVERY occurrence in `questions`, link them with
  group_id to a `question_groups` table (canonical_text). Duplicates found by
  embedding similarity > ~0.85, confirmed by an LLM, reviewed by me.
- Counting questions ("most asked") → plain SQL. Meaning questions
  ("similar to X") → semantic search with pgvector. Explain/solve → LLM, grounded.
- LangChain for components, LangGraph for orchestration.
- API keys in `.env`, never committed.

## Build plan (DBMS end to end first; AOA and OS reuse the pipeline)
PHASE 1 — Data
 1. Project setup: venv, pdfplumber, requirements.txt, folders, git, .gitignore
 2. `src/inspect_pdf.py`: check if papers are text or scanned
 3. `src/split_questions.py`: split into sub-questions (teach regex)
 4. `src/tag_questions.py`: LLM tags module/topic/subtopic/type as JSON,
    validated against the official MU module list; I review by hand
 5. Manual review + cleanup of DBMS JSON
PHASE 2 — Database + embeddings
 6. Postgres + pgvector in Docker (explain containers, ports, volumes)
 7. Schema (questions, question_groups) + load JSON
 8. Generate embeddings, store them, then build duplicate groups
PHASE 3 — Tools as plain, tested functions
 9. search_questions: semantic search + metadata filters + similarity threshold
10. topic_stats / most_repeated: SQL counts, repeats, weightage, year coverage
11. Hybrid search (vector + Postgres full-text)
PHASE 4 — Agent
12. LangGraph basics with a toy example: state, nodes, edges
13. Wrap tools; build the router agent (count vs search vs explain)
14. Multi-turn memory
PHASE 5 — More subjects
15. Add AOA, then OS, using the same scripts (only new syllabus lists)
PHASE 6 — Features
16. Answer generation sized to marks (5 vs 10), clearly labelled
17. Mock paper generator in MU's pattern, weighted by frequency
18. Study planner (days left + topic stats + syllabus)
PHASE 7 — Finish
19. Eval set: 20–30 test queries; measure tool choice and correctness
20. Streamlit UI + README (architecture diagram, design decisions)

## Environment
- Python 3.14.4, virtual environment in `venv/` (not `.venv`)
- Activate with: `source venv/bin/activate`
- Installed libraries: see requirements.txt
- LLM: Groq API, key in `.env` as GROQ_API_KEY. Models (chosen by me; separate daily quotas): `qwen/qwen3.8-27b` only for reading page images, `openai/gpt-oss-120b` for all text steps

## Progress
- [x] Step 1 — Project setup
- [x] Step 2 — inspect_pdf.py
  Findings (DBMS, plain `extract_text()`): 2024-dec and 2025-may = no text
  layer (pure scans); 2023-may and 2023-dec = tiny, garbled OCR layer;
  2024-may = real digital text but scrambled by the diagonal watermark.
  → No DBMS paper gives clean text as-is. Splitting approach still to decide.
- [x] Steps 3-20 — built in one go at my request; walkthrough in `EXPLAINED.md`.
  Splitting = vision LLM page by page. DB = Docker on port 5433. Embeddings = fastembed (local).
- [x] Phase 8 (Dec 2026, at my request): retrieval pipeline `src/retrieval.py` (filters → hybrid
  → cross-encoder rerank → cut-offs), measured with `src/eval_retrieval.py`; Streamlit replaced by
  FastAPI (`src/api.py`) + React/TypeScript (`frontend/`); Dockerfile + app service in compose.
- [ ] I still need to: read EXPLAINED.md, check `data/syllabus/*.json` against the official
  syllabus, review `data/processed/*_review.csv` and `data/review/*_duplicate_pairs.json`,
  and write the first git commit myself.
