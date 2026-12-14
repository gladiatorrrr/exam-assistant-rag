"""The retrieval pipeline: metadata filters -> hybrid search -> cross-encoder rerank.

    query ──► 1. parse_query      "10 mark numericals on paging from 2024"
              │                    -> filters {marks: 10, qtype: numerical, year: 2024}
              │                    -> clean query "paging"
              ▼
              2. candidates        vector search (meaning)  ┐  top 40 each, both limited
                                   full-text search (words) ┘  by the SAME SQL filters,
                                   merged with Reciprocal Rank Fusion (RRF)
              ▼
              3. rerank            a cross-encoder reads (query, question) TOGETHER and
                                   scores how well the question answers the query
              ▼
              4. cut-offs          if even the BEST match scores low, return nothing:
                                   "B+ tree indexing" (never asked) gives [] instead of
                                   5 random questions; below it, drop clearly unrelated rows

Why each stage exists:
- Filters run INSIDE the SQL, before ranking. Filtering after ranking can leave you
  with 0 of your top 5 if none happened to be from 2024.
- Embeddings (bi-encoder) compress query and question SEPARATELY into vectors: fast,
  good at meaning, weak at exact terms. Full-text is the opposite ("BCNF", "2PL").
  RRF fuses them by rank, so the scores don't have to be comparable.
- A cross-encoder is far more accurate than comparing two vectors, but too slow to
  run over every row. So we use the fast stages to shortlist ~40, then rerank only those.
"""
import math
import re
import time
from dataclasses import asdict, dataclass
from functools import lru_cache

from db import connect, embed_query

RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"  # 80 MB, CPU; chosen by eval_retrieval.py
# If the BEST reranked match scores below this, nothing relevant exists. In the eval,
# unasked topics topped out at 0.0006 and real queries started at ~0.3, so 0.01
# sits safely between them. (Score = sigmoid of the model's logit, 0..1.)
NO_ANSWER_SCORE = 0.01
# Below the best match, results scoring under this are dropped as unrelated. Measured
# trade-off: 0 keeps recall@5 at 0.975 but only a third of shown results are relevant
# (precision@10 0.33); 0.0005 gives recall@5 0.94 with precision 0.80.
KEEP_SCORE = 0.0005
CANDIDATES = 20  # per list (vector, keyword); the union is reranked
RRF_K = 60  # standard RRF constant: damps the gap between rank 1 and rank 2

RESULT_FIELDS = """q.id, q.subject, q.year, q.session, q.q_no, q.marks, q.text,
                   q.module, q.topic, q.subtopic, q.type, q.group_id"""


# --------------------------------------------------------------------- 1. filters
@dataclass
class Filters:
    subject: str | None = None   # dbms / aoa / os
    year: int | None = None
    session: str | None = None   # may / december
    module: str | None = None    # "M3" or a full module name
    qtype: str | None = None     # theory / numerical / diagram / compare
    marks: int | None = None

    def merged_with(self, other: "Filters") -> "Filters":
        """Values set in `other` win (explicit UI/agent filters beat parsed ones)."""
        mine, theirs = asdict(self), asdict(other)
        return Filters(**{k: theirs[k] if theirs[k] not in (None, "") else mine[k] for k in mine})

    def active(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


SUBJECT_WORDS = {
    "dbms": r"\bdbms\b|\bdatabases?\b",
    "aoa": r"\baoa\b|\banalysis of algorithms?\b",
    "os": r"\bos\b|\boperating systems?\b",
}
# Exam abbreviations the reranker doesn't know. Papers write "2PL", students type
# "two phase locking" (or the reverse), and a small English model sees no link.
# expand() writes the long form next to the short one, on BOTH sides, before ranking.
# (Case-sensitive keys are ones that are also normal words: "RAG", "ER", "RR".)
GLOSSARY = {
    "2PL": "two phase locking", "DBA": "database administrator",
    "ACID": "atomicity consistency isolation durability", "BCNF": "Boyce-Codd normal form",
    "DDL": "data definition language", "DML": "data manipulation language",
    "DCL": "data control language", "TCL": "transaction control language",
    "EER": "enhanced entity relationship", "ER": "entity relationship",
    "FD": "functional dependency", "KMP": "Knuth Morris Pratt",
    "LCS": "longest common subsequence", "MST": "minimum spanning tree",
    "TSP": "travelling salesman problem", "PCB": "process control block",
    "TLB": "translation lookaside buffer", "RAG": "resource allocation graph",
    "WFG": "wait for graph", "FCFS": "first come first served", "SJF": "shortest job first",
    "SRTN": "shortest remaining time next", "RR": "round robin", "LRU": "least recently used",
    "FIFO": "first in first out", "SSTF": "shortest seek time first",
    "ULT": "user level thread", "KLT": "kernel level thread",
    "IPC": "inter process communication",
}
CASE_SENSITIVE = {"RAG", "ER", "RR", "FD"}
_ABBREV = re.compile(r"\b(" + "|".join(sorted(map(re.escape, GLOSSARY), key=len, reverse=True)) + r")\b",
                     re.IGNORECASE)


def expand(text: str) -> str:
    """'Explain 2PL' -> 'Explain 2PL (two phase locking)'."""
    def add_long_form(m):
        key = m.group(1).upper()
        if key in CASE_SENSITIVE and m.group(1) != key:
            return m.group(0)  # "rag"/"er" in normal text are not abbreviations
        return f"{m.group(0)} ({GLOSSARY[key]})"
    return _ABBREV.sub(add_long_form, text)


# Words that say nothing about the TOPIC. Removing them stops full-text search
# from matching every question that contains "explain" or "question".
NOISE = re.compile(
    r"\b(show|list|find|give|get|me|all|any|some|the|a|an|of|on|in|for|from|about|"
    r"related|to|questions?|qs|pyqs?|asked|previous|past|years?|papers?|exam|"
    r"explain|describe|discuss|write|define|what|is|are|with|examples?|suitable)\b",
    re.IGNORECASE)


def parse_query(query: str) -> tuple[str, Filters]:
    """Pull metadata the user TYPED into the query out of it, with simple rules.

    Rules, not an LLM: instant, free, testable, and they never invent a filter. They
    only catch explicit cues ("2024", "december", "10 marks", "numericals",
    "module 3"); anything vaguer is left to the search itself."""
    text, f = query, Filters()

    def take(pattern, setter):
        nonlocal text
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            setter(match)
            text = text[:match.start()] + " " + text[match.end():]

    take(r"\b(20(?:2[2-9]))\b", lambda m: setattr(f, "year", int(m.group(1))))
    take(r"\b(dec(?:ember)?|may)\b", lambda m: setattr(
        f, "session", "may" if m.group(1).lower() == "may" else "december"))
    take(r"\b(\d{1,2})\s*-?\s*marks?(?:er)?\b", lambda m: setattr(f, "marks", int(m.group(1))))
    take(r"\b(?:module|mod|unit)\s*-?\s*(\d)\b|\bm(\d)\b",
         lambda m: setattr(f, "module", f"M{m.group(1) or m.group(2)}"))
    take(r"\b(numericals?|problems to solve|sums)\b", lambda m: setattr(f, "qtype", "numerical"))
    # Subject words set the filter but STAY in the text: removing "database" from
    # "responsibilities of the database administrator" destroys the meaning.
    for subject, pattern in SUBJECT_WORDS.items():
        if re.search(pattern, text, re.IGNORECASE):
            f.subject = subject
            break

    clean = keyword_text(text)
    return clean or query.strip(), f


def where_clause(f: Filters) -> tuple[str, dict]:
    """SQL WHERE for the filters. Values go in params (never pasted into SQL)."""
    clauses, params = [], {}
    for column, value in (("subject", f.subject), ("year", f.year), ("session", f.session),
                          ("type", f.qtype), ("marks", f.marks)):
        if value not in (None, ""):
            clauses.append(f"q.{column} = %({column})s")
            params[column] = value
    if f.module:
        if re.fullmatch(r"M\d", f.module, re.IGNORECASE):  # "M3" -> "M3 Relational ..."
            clauses.append("q.module ILIKE %(module)s")
            params["module"] = f.module.upper() + " %"
        else:
            clauses.append("q.module = %(module)s")
            params["module"] = f.module
    return (" AND ".join(clauses) or "TRUE"), params


# --------------------------------------------------------------------- 2. candidates
def keyword_text(text: str) -> str:
    """Remove words that say nothing about the topic ("show", "questions", "explain")."""
    return re.sub(r"\s+", " ", NOISE.sub(" ", text)).strip(" ,.?")


def hybrid_candidates(clean_query: str, f: Filters, n=CANDIDATES):
    """Top-n by vector + top-n by full-text, fused with RRF. Each row keeps both ranks.

    `clean_query` already has filler words removed (keyword_text).
    Full-text uses OR between words (plainto_tsquery gives AND; we swap & for |):
    with AND, "deadlock wait die" only matches questions containing ALL three words,
    so most natural queries got zero keyword hits."""
    where, params = where_clause(f)
    query = expand(clean_query)
    params.update(vec=embed_query(query), words=query,
                  n=n, rrf_k=RRF_K)
    sql = f"""
    WITH tsq AS (
        SELECT NULLIF(replace(plainto_tsquery('english', %(words)s)::text, '&', '|'), '')::tsquery AS q
    ),
    vector_hits AS (
        SELECT q.id, ROW_NUMBER() OVER (ORDER BY q.embedding <=> %(vec)s) AS rank,
               1 - (q.embedding <=> %(vec)s) AS similarity
        FROM questions q
        WHERE {where} AND q.embedding IS NOT NULL
        ORDER BY q.embedding <=> %(vec)s LIMIT %(n)s
    ),
    text_hits AS (
        SELECT q.id, ROW_NUMBER() OVER (ORDER BY ts_rank_cd(q.tsv, tsq.q) DESC) AS rank
        FROM questions q, tsq
        WHERE {where} AND tsq.q IS NOT NULL AND q.tsv @@ tsq.q
        ORDER BY ts_rank_cd(q.tsv, tsq.q) DESC LIMIT %(n)s
    )
    SELECT {RESULT_FIELDS},
           v.rank AS vector_rank, t.rank AS keyword_rank, v.similarity,
           COALESCE(1.0 / (%(rrf_k)s + v.rank), 0) + COALESCE(1.0 / (%(rrf_k)s + t.rank), 0) AS rrf
    FROM vector_hits v FULL OUTER JOIN text_hits t ON t.id = v.id
    JOIN questions q ON q.id = COALESCE(v.id, t.id)
    ORDER BY rrf DESC"""
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    for row in rows:
        row["rrf"] = round(float(row["rrf"]), 5)
        row["similarity"] = None if row["similarity"] is None else round(float(row["similarity"]), 3)
        row["marks"] = float(row["marks"])
    return rows


# --------------------------------------------------------------------- 3. rerank
@lru_cache(maxsize=4)
def reranker(model=RERANK_MODEL):
    """Load a cross-encoder once (first call downloads it, then it's cached on disk)."""
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    return TextCrossEncoder(model)


def rerank(clean_query: str, rows: list[dict], model=RERANK_MODEL) -> list[dict]:
    """Score each (query, question) pair with the cross-encoder, best first.

    The model outputs a raw logit (any real number); a sigmoid squashes it to 0..1
    so a threshold is easy to read. We include the topic (short and precise) and cut
    long questions: the wording that says WHAT is asked comes first; the long tail is
    usually data (tables, numbers) that costs time and adds nothing to relevance."""
    if not rows:
        return rows
    docs = [expand(f"{r['topic'] or ''}: {r['text'][:600]}") for r in rows]
    logits = list(reranker(model).rerank(expand(clean_query), docs))
    for row, logit in zip(rows, logits):
        row["rerank_score"] = round(1 / (1 + math.exp(-float(logit))), 4)
    return sorted(rows, key=lambda r: r["rerank_score"], reverse=True)


# --------------------------------------------------------------------- 4. pipeline
def retrieve(query: str, filters: Filters | None = None, k=5, use_rerank=True,
             auto_filters=True, min_score=NO_ANSWER_SCORE, keep_score=KEEP_SCORE,
             candidates=CANDIDATES,
             model=RERANK_MODEL) -> dict:
    """Run the whole pipeline. Returns results plus what happened at each stage,
    so the UI (and you, when debugging) can see WHY a question was returned."""
    timings = {}
    t0 = time.perf_counter()
    clean, parsed = parse_query(query) if auto_filters else (keyword_text(query) or query, Filters())
    final = parsed.merged_with(filters or Filters())
    timings["parse_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    t0 = time.perf_counter()
    rows = hybrid_candidates(clean, final, n=candidates)
    timings["hybrid_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    n_candidates = len(rows)

    if use_rerank:
        t0 = time.perf_counter()
        rows = rerank(clean, rows, model)
        # Two cut-offs, because one threshold can't do both jobs: a strict one on the
        # BEST match ("does anything relevant exist?") and a very low one on the rest
        # (a strict per-row cut also dropped relevant, differently worded questions).
        if rows and rows[0]["rerank_score"] < min_score:
            rows = []
        rows = rows[:1] + [r for r in rows[1:] if r["rerank_score"] >= keep_score]
        timings["rerank_ms"] = round((time.perf_counter() - t0) * 1000, 1)

    return {
        "query": query,
        "search_text": clean,
        "filters": final.active(),
        "parsed_filters": parsed.active(),
        "candidates": n_candidates,
        "results": rows[:k],
        "timings": timings,
    }


if __name__ == "__main__":
    import json
    import sys
    out = retrieve(" ".join(sys.argv[1:]) or "10 mark numericals on page replacement from 2024")
    print(json.dumps({**out, "results": [
        {k: r[k] for k in ("id", "rerank_score", "vector_rank", "keyword_rank")} | {"text": r["text"][:80]}
        for r in out["results"]]}, indent=2, default=str))
