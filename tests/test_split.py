"""Unit tests for the pure helper functions in split_questions.py (no LLM, no DB)."""
from split_questions import build_records, infer_marks, make_q_no, parse_filename

LONG = "be_computer-engineering_semester-4_2024_may_database-management-systemrev-2019-c-scheme.pdf"


def test_parse_long_filename():
    assert parse_filename(LONG) == {"subject": "dbms", "year": 2024, "session": "may"}


def test_parse_long_filename_december_aoa():
    name = LONG.replace("2024_may", "2023_december").replace(
        "database-management-system", "analysis-of-algorithm")
    assert parse_filename(name) == {"subject": "aoa", "year": 2023, "session": "december"}


def test_parse_short_filename():
    assert parse_filename("dbms_2024_dec.pdf") == {"subject": "dbms", "year": 2024, "session": "december"}


def test_parse_unknown_filename():
    assert parse_filename("notes.pdf") is None


def test_make_q_no():
    assert make_q_no(1, "a") == "Q1a"
    assert make_q_no(2, "(B)") == "Q2b"
    assert make_q_no(6, "") == "Q6"
    assert make_q_no(1, "3") == "Q1.3"


def test_infer_marks_any_four():
    assert infer_marks("Attempt any FOUR", 20, 5) == 5


def test_infer_marks_digit_and_equal_split():
    assert infer_marks("Solve any 2", 20, 3) == 10
    assert infer_marks("", 20, 4) == 5
    assert infer_marks("Attempt any four", None, 5) is None


def _records(groups):
    problems = []
    meta = {"subject": "dbms", "year": 2024, "session": "may"}
    return build_records(meta, "dbms_2024_may", "x.pdf", groups, problems), problems


def test_continuation_is_glued_on():
    groups = [
        (1, {"q": 3, "instruction": "", "total": None,
             "parts": [{"p": "a", "m": 10, "t": "Write SQL for the schema below"}]}),
        (2, {"q": 3, "parts": [{"p": "a", "cont": True, "t": "a) Find all employees"},
                               {"p": "b", "m": 10, "t": "Explain relational algebra"}]}),
    ]
    records, problems = _records(groups)
    assert [r["q_no"] for r in records] == ["Q3a", "Q3b"]
    assert "Find all employees" in records[0]["text"]
    assert problems == []


def test_inferred_marks_and_or_options():
    groups = [(1, {"q": 1, "instruction": "Attempt any FOUR", "total": 20,
                   "parts": [{"p": "a", "m": None, "t": "Explain ACID properties"},
                             {"p": "b", "m": 5, "t": "Explain triggers"},
                             {"p": "b", "m": 5, "t": "Explain views", "or": True}]})]
    records, _ = _records(groups)
    assert records[0]["marks"] == 5 and records[0]["marks_inferred"] is True
    assert [r["id"] for r in records] == ["dbms_2024_may_Q1a", "dbms_2024_may_Q1b",
                                          "dbms_2024_may_Q1b_opt2"]


def test_invalid_parts_are_reported_not_kept():
    groups = [(1, {"q": 2, "parts": [{"p": "a", "m": 99, "t": "Explain deadlock"},
                                     {"p": "b", "m": 10, "t": "..."}]})]
    records, problems = _records(groups)
    assert records == []
    assert len(problems) == 2


def test_total_below_20_is_marks_per_part():
    groups = [(1, {"q": 2, "instruction": "", "total": 10,
                   "parts": [{"p": "a", "m": None, "t": "Explain joins"},
                             {"p": "b", "m": None, "t": "Explain views"}]})]
    assert [r["marks"] for r in _records(groups)[0]] == [10, 10]


def test_mcqs_without_printed_marks_share_20():
    parts = [{"p": str(i), "m": None, "t": f"Question number {i}"} for i in range(1, 11)]
    records, problems = _records([(1, {"q": 1, "instruction": "Choose", "total": None, "parts": parts})])
    assert [r["marks"] for r in records] == [2] * 10 and problems == []
