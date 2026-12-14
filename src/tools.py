"""Phase 3: the assistant's tools, as plain Python functions (no LLM inside).

NOTE: search now goes through src/retrieval.py (filters -> hybrid -> rerank). The two
search functions below are the original Phase 3 versions, kept as the BASELINE that
src/eval_retrieval.py compares against.

Each tool answers one KIND of question:
  search_questions  - "find questions about X"       -> semantic (vector) search
  hybrid_search     - same, but also matches exact words (e.g. "2PL", "BCNF")
  topic_stats       - "which topics carry most marks" -> SQL GROUP BY
  most_repeated     - "most repeated questions"       -> SQL over question_groups
  year_coverage     - "which papers do you have"      -> SQL

Keeping them as plain functions means we can TEST them without an LLM, and the
agent (Phase 4) only has to choose which one to call.
"""
from db import connect, embed_query

RESULT_FIELDS = """q.id, q.subject, q.year, q.session, q.q_no, q.marks, q.text,
                   q.module, q.topic, q.subtopic, q.type, q.group_id"""


def _filters(subject=None, module=None, topic=None, year=None, qtype=None):
    """Build a WHERE clause from optional filters. Values go in params, never
    pasted into the SQL string, which prevents SQL injection."""
    clauses, params = [], {}
    for column, value in (("subject", subject), ("module", module), ("topic", topic),
                          ("year", year), ("type", qtype)):
        if value not in (None, ""):
            if column == "module" and isinstance(value, str) and len(value) <= 3:
                clauses.append("q.module ILIKE %(module)s")  # allow "M3" shorthand
                params["module"] = value + " %"
            else:
                clauses.append(f"q.{column} = %({column})s")
                params[column] = value
    where = " AND ".join(clauses) if clauses else "TRUE"
    return where, params


def search_questions(query, subject=None, module=None, topic=None, year=None,
                     qtype=None, k=5, min_similarity=0.55):
    """Semantic search: questions whose MEANING is closest to `query`.

    min_similarity drops weak matches, so a query about something that was never
    asked returns [] instead of five random questions."""
    where, params = _filters(subject, module, topic, year, qtype)
    params.update(vec=embed_query(query), k=k, min_sim=min_similarity)
    sql = f"""
        SELECT {RESULT_FIELDS}, 1 - (q.embedding <=> %(vec)s) AS similarity
        FROM questions q
        WHERE {where} AND q.embedding IS NOT NULL
          AND 1 - (q.embedding <=> %(vec)s) >= %(min_sim)s
        ORDER BY q.embedding <=> %(vec)s
        LIMIT %(k)s"""
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    for row in rows:
        row["similarity"] = round(float(row["similarity"]), 3)
    return rows


def hybrid_search(query, subject=None, module=None, topic=None, year=None,
                  qtype=None, k=5, candidates=30):
    """Vector search + Postgres full-text search, merged with Reciprocal Rank Fusion.

    Vector search understands meaning ("locking protocol" ~ "2PL") but can miss
    exact tokens; full-text search is the opposite. RRF score = sum of 1/(60 + rank)
    over both lists: items ranked high in EITHER list float to the top."""
    where, params = _filters(subject, module, topic, year, qtype)
    params.update(vec=embed_query(query), text=query, n=candidates, k=k)
    sql = f"""
    WITH vector_hits AS (
        SELECT q.id, ROW_NUMBER() OVER (ORDER BY q.embedding <=> %(vec)s) AS rank
        FROM questions q
        WHERE {where} AND q.embedding IS NOT NULL
        ORDER BY q.embedding <=> %(vec)s LIMIT %(n)s
    ),
    text_hits AS (
        SELECT q.id, ROW_NUMBER() OVER (
                   ORDER BY ts_rank(q.tsv, websearch_to_tsquery('english', %(text)s)) DESC
               ) AS rank
        FROM questions q
        WHERE {where} AND q.tsv @@ websearch_to_tsquery('english', %(text)s)
        LIMIT %(n)s
    ),
    fused AS (
        SELECT id, SUM(1.0 / (60 + rank)) AS score
        FROM (SELECT * FROM vector_hits UNION ALL SELECT * FROM text_hits) both_lists
        GROUP BY id
    )
    SELECT {RESULT_FIELDS}, ROUND(f.score::numeric, 4) AS score
    FROM fused f JOIN questions q ON q.id = f.id
    ORDER BY f.score DESC
    LIMIT %(k)s"""
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    for row in rows:
        row["score"] = float(row["score"])
    return rows


def topic_stats(subject, by="topic", module=None, limit=15):
    """Count questions and marks per module/topic/subtopic.

    - times_asked  : number of question rows (OR alternatives excluded)
    - papers       : in how many different papers it appeared
    - total_marks  : sum of marks
    - weightage_pct: its share of all marks in the subject
    - years        : which years it appeared in"""
    if by not in ("module", "topic", "subtopic"):
        raise ValueError("by must be 'module', 'topic' or 'subtopic'")
    where, params = _filters(subject=subject, module=module)
    sql = f"""
        SELECT q.{by} AS name,
               COUNT(*)                              AS times_asked,
               COUNT(DISTINCT q.source_file)         AS papers,
               SUM(q.marks)                          AS total_marks,
               ROUND((100.0 * SUM(q.marks) / SUM(SUM(q.marks)) OVER ())::numeric, 1)
                                                     AS weightage_pct,
               ARRAY_AGG(DISTINCT q.year ORDER BY q.year) AS years
        FROM questions q
        WHERE {where} AND NOT q.is_or_option AND q.{by} IS NOT NULL
        GROUP BY q.{by}
        ORDER BY total_marks DESC, times_asked DESC
        LIMIT %(limit)s"""
    params["limit"] = limit
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    for row in rows:
        row["total_marks"] = float(row["total_marks"])
        row["weightage_pct"] = float(row["weightage_pct"])
    return rows


def most_repeated(subject, module=None, limit=10, min_times=2):
    """Questions asked in several papers (same group_id), most repeated first."""
    where, params = _filters(subject=subject, module=module)
    params.update(limit=limit, min_times=min_times)
    sql = f"""
        SELECT g.id AS group_id, g.canonical_text,
               COUNT(DISTINCT q.source_file) AS times_asked,
               MIN(q.module) AS module, MIN(q.topic) AS topic,
               ARRAY_AGG(q.year || ' ' || q.session || ' ' || q.q_no || ' (' || q.marks || 'm)'
                         ORDER BY q.year, q.session) AS occurrences
        FROM questions q JOIN question_groups g ON g.id = q.group_id
        WHERE {where}
        GROUP BY g.id, g.canonical_text
        HAVING COUNT(DISTINCT q.source_file) >= %(min_times)s
        ORDER BY times_asked DESC, g.id
        LIMIT %(limit)s"""
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def year_coverage(subject=None):
    """Which papers are in the database, with question counts."""
    where, params = _filters(subject=subject)
    sql = f"""
        SELECT q.subject, q.year, q.session, COUNT(*) AS questions
        FROM questions q WHERE {where}
        GROUP BY q.subject, q.year, q.session
        ORDER BY q.subject, q.year, q.session"""
    with connect() as conn:
        return conn.execute(sql, params).fetchall()
