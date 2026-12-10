"""Unit tests for tag validation in tag_questions.py (no LLM)."""
from tag_questions import check_tag

SYLLABUS = {"subject": "dbms", "modules": {
    "M5 Relational Database Design": ["Functional Dependencies", "Normal Forms (1NF, 2NF, 3NF, BCNF)"],
    "M6 Transactions, Concurrency Control and Recovery": ["Deadlock Handling"],
}}


def tag(**overrides):
    base = {"module": "M5 Relational Database Design", "topic": "Functional Dependencies",
            "subtopic": "FD closure", "type": "theory"}
    return {**base, **overrides}


def test_valid_tag():
    assert check_tag(tag(), SYLLABUS) is None


def test_module_shorthand_is_fixed():
    t = tag(module="M5")
    assert check_tag(t, SYLLABUS) is None
    assert t["module"] == "M5 Relational Database Design"


def test_topic_capitalisation_is_fixed():
    t = tag(topic="functional dependencies")
    assert check_tag(t, SYLLABUS) is None
    assert t["topic"] == "Functional Dependencies"


def test_invented_module_rejected():
    assert "module" in check_tag(tag(module="Database Basics"), SYLLABUS)


def test_topic_from_wrong_module_rejected():
    assert "topic" in check_tag(tag(topic="Deadlock Handling"), SYLLABUS)


def test_bad_type_rejected():
    assert "type" in check_tag(tag(type="essay"), SYLLABUS)
