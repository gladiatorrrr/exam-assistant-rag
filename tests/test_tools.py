"""Tests for the tools against the real database (skipped if it isn't running/loaded).

These are "integration tests": they check the SQL + data together, e.g. that filters
are respected and that counts add up, without involving the LLM.
"""
import pytest

try:
    from db import connect
    with connect() as _conn:
        _N = _conn.execute(
            "SELECT count(*) AS n FROM questions WHERE subject = 'dbms' AND embedding IS NOT NULL"
        ).fetchone()["n"]
except Exception:  # database down or schema missing
    _N = 0

pytestmark = pytest.mark.skipif(_N == 0, reason="DBMS data not loaded in Postgres")

from tools import hybrid_search, most_repeated, search_questions, topic_stats, year_coverage  # noqa: E402


def test_search_finds_normalization():
    hits = search_questions("normalization 1NF 2NF 3NF BCNF", subject="dbms", k=5)
    assert hits, "expected at least one hit"
    assert any("Normal Forms" in (h["topic"] or "") for h in hits)


def test_search_respects_filters():
    hits = search_questions("explain", subject="dbms", year=2024, k=10, min_similarity=0)
    assert hits and all(h["subject"] == "dbms" and h["year"] == 2024 for h in hits)


def test_search_threshold_filters_nonsense():
    assert search_questions("recipe for butter chicken", subject="dbms", min_similarity=0.75) == []


def test_hybrid_search_exact_token():
    hits = hybrid_search("BCNF", subject="dbms", k=5)
    assert any("BCNF" in h["text"] for h in hits)


def test_topic_stats_weightage_sums_to_100():
    rows = topic_stats("dbms", by="module", limit=50)
    assert rows
    assert abs(sum(r["weightage_pct"] for r in rows) - 100) < 1.0


def test_topic_stats_counts_match_table():
    rows = topic_stats("dbms", by="module", limit=50)
    with connect() as conn:
        n = conn.execute(
            "SELECT count(*) AS n FROM questions WHERE subject='dbms' AND NOT is_or_option "
            "AND module IS NOT NULL").fetchone()["n"]
    assert sum(r["times_asked"] for r in rows) == n


def test_topic_stats_rejects_bad_group_by():
    with pytest.raises(ValueError):
        topic_stats("dbms", by="text; DROP TABLE questions")


def test_most_repeated_really_repeated():
    for row in most_repeated("dbms", limit=10):
        assert row["times_asked"] >= 2
        assert len(row["occurrences"]) >= 2


def test_year_coverage_has_five_dbms_papers():
    assert len(year_coverage("dbms")) == 5
