"""Tests for the retrieval pipeline (src/retrieval.py).

parse_query tests are pure unit tests (no database). The pipeline tests need
Postgres with loaded data and are skipped otherwise.
"""
import pytest

from retrieval import Filters, parse_query, where_clause


@pytest.mark.parametrize("query, expected, clean", [
    ("10 mark numericals on page replacement from 2024",
     {"marks": 10, "qtype": "numerical", "year": 2024}, "page replacement"),
    ("december 2023 OS questions on threads",
     {"session": "december", "year": 2023, "subject": "os"}, "OS threads"),  # subject words stay
    ("dbms module 3 questions", {"subject": "dbms", "module": "M3"}, ""),
    ("explain deadlock", {}, "deadlock"),
    ("5 marks questions on banker's algorithm", {"marks": 5}, "banker's algorithm"),
])
def test_parse_query(query, expected, clean):
    text, f = parse_query(query)
    assert f.active() == expected
    if clean:
        assert text == clean


def test_parse_query_never_returns_empty_text():
    text, f = parse_query("dbms 2024 questions")
    assert text  # falls back to the original query so the search still has words
    assert f.active() == {"subject": "dbms", "year": 2024}


def test_glossary_expands_abbreviations():
    from retrieval import expand
    assert expand("Explain 2PL") == "Explain 2PL (two phase locking)"
    assert expand("role of dba") == "role of dba (database administrator)"
    assert expand("a rag doll") == "a rag doll"  # case-sensitive: not "resource allocation graph"


def test_explicit_filters_win_over_parsed():
    _, parsed = parse_query("2024 deadlock")
    final = parsed.merged_with(Filters(year=2023, subject="dbms"))
    assert final.active() == {"year": 2023, "subject": "dbms"}


def test_where_clause_uses_parameters_not_string_pasting():
    where, params = where_clause(Filters(subject="dbms'; DROP TABLE questions; --", module="M3"))
    assert "DROP" not in where           # the value is never inside the SQL text
    assert params["module"] == "M3 %"     # "M3" shorthand -> prefix match


# ------------------------------------------------------------- needs the database
try:
    from db import connect
    with connect() as _conn:
        _N = _conn.execute("SELECT count(*) AS n FROM questions WHERE embedding IS NOT NULL").fetchone()["n"]
except Exception:
    _N = 0
needs_db = pytest.mark.skipif(_N == 0, reason="data not loaded in Postgres")


@needs_db
def test_filters_are_applied_inside_search():
    from retrieval import retrieve
    out = retrieve("10 mark numericals on page replacement", k=10)
    assert out["results"]
    assert all(r["marks"] == 10 and r["type"] == "numerical" for r in out["results"])


@needs_db
def test_reranked_results_are_sorted_and_relevant():
    from retrieval import retrieve
    out = retrieve("wait-die and wound-wait", k=5)
    scores = [r["rerank_score"] for r in out["results"]]
    assert scores == sorted(scores, reverse=True)
    assert "wound-wait" in out["results"][0]["text"].lower()


@needs_db
def test_unasked_topic_returns_nothing():
    from retrieval import retrieve
    assert retrieve("recipe for butter chicken")["results"] == []


@needs_db
def test_keyword_stage_catches_exact_terms():
    from retrieval import hybrid_candidates
    rows = hybrid_candidates("BCNF", Filters(subject="dbms"))
    assert any(r["keyword_rank"] for r in rows if "BCNF" in r["text"])
