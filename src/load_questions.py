"""Step 7: create the schema and load <subject>_final.json into Postgres.

Usage:  python src/load_questions.py dbms

"Upsert" = INSERT, or UPDATE if the id already exists. So re-running after a
correction updates rows instead of creating duplicates. If a question's TEXT
changed, its old embedding is wrong, so we clear it (embed_questions.py refills it).
"""
import json
import sys

from db import apply_schema, connect
from llm import PROJECT_ROOT

COLUMNS = [
    "id", "subject", "year", "session", "q_no", "marks", "marks_inferred",
    "is_or_option", "group_instruction", "has_diagram", "text", "module",
    "topic", "subtopic", "type", "source_file", "page",
]

UPSERT = f"""
INSERT INTO questions ({", ".join(COLUMNS)})
VALUES ({", ".join("%(" + c + ")s" for c in COLUMNS)})
ON CONFLICT (id) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c != "id")},
    embedding = CASE WHEN questions.text = EXCLUDED.text
                     THEN questions.embedding ELSE NULL END
"""


def main(subject):
    final_file = PROJECT_ROOT / "data" / "processed" / f"{subject}_final.json"
    if not final_file.exists():
        sys.exit(f"Run review_questions.py {subject} first")
    questions = json.loads(final_file.read_text())
    for q in questions:  # vision models misread graphs, so warn wherever the text is shown
        q["text"] = q["text"].replace("[Diagram:", "[Diagram (AI-read, check the original paper):")

    apply_schema()
    with connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(UPSERT, [{c: q.get(c) for c in COLUMNS} for q in questions])
            # Remove rows that no longer exist in the file (e.g. deleted in review).
            cur.execute(
                "DELETE FROM questions WHERE subject = %s AND NOT (id = ANY(%s))",
                (subject, [q["id"] for q in questions]),
            )
            removed = cur.rowcount
        count = conn.execute(
            "SELECT count(*) AS n FROM questions WHERE subject = %s", (subject,)
        ).fetchone()["n"]
    print(f"Loaded {len(questions)} {subject} questions ({removed} stale rows removed). "
          f"Table now has {count} {subject} rows.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python src/load_questions.py <subject>")
    main(sys.argv[1])
