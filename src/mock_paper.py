"""Phase 6, step 17: generate a mock paper in MU's pattern, weighted by frequency.

Usage:  python src/mock_paper.py dbms [--seed 7]

MU Rev-2019 pattern (80 marks, 3 hours):
  Q1   : five 5-mark parts, attempt any four        (20)
  Q2-Q6: two 10-mark parts each, attempt any three   (3 x 20)

How questions are picked:
- Candidates are question GROUPS (a repeated question counts once).
- Weight = how many papers it appeared in, so frequently asked questions are more
  likely to show up, but rare ones still can (it's a random draw, not a top-N list).
- No topic appears twice, and Q2-Q6 spread across modules (max 2 parts per module).
- --seed makes the draw repeatable (same seed -> same paper).
"""
import argparse
import random

from db import connect

POOL_SQL = """
SELECT g.id, g.canonical_text AS text,
       COUNT(DISTINCT q.source_file) AS times_asked,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY q.marks) AS marks,
       MIN(q.module) AS module, MIN(q.topic) AS topic
FROM question_groups g JOIN questions q ON q.group_id = g.id
WHERE g.subject = %s AND NOT q.is_or_option AND q.marks >= 5
GROUP BY g.id, g.canonical_text
"""


def _draw(pool, n, rng, used_topics, module_limit=None, module_counts=None):
    """Weighted random draw without replacement, respecting topic/module limits."""
    chosen, pool = [], list(pool)
    while pool and len(chosen) < n:
        pick = rng.choices(pool, weights=[g["times_asked"] for g in pool], k=1)[0]
        pool.remove(pick)
        if pick["topic"] in used_topics:
            continue
        if module_limit and module_counts.get(pick["module"], 0) >= module_limit:
            continue
        chosen.append(pick)
        used_topics.add(pick["topic"])
        if module_counts is not None:
            module_counts[pick["module"]] = module_counts.get(pick["module"], 0) + 1
    return chosen


def generate_mock_paper(subject, seed=None):
    """Return {'Q1': [...5 parts], 'Q2': [...2 parts], ...}. Each part has text, marks, module."""
    rng = random.Random(seed)
    with connect() as conn:
        pool = conn.execute(POOL_SQL, (subject,)).fetchall()
    if not pool:
        raise ValueError(f"No questions for {subject}: load data and build groups first")

    short = [g for g in pool if float(g["marks"]) <= 6]
    long_ = [g for g in pool if float(g["marks"]) > 6]
    used_topics = set()

    q1 = _draw(short, 5, rng, used_topics)
    if len(q1) < 5:  # not enough 5-mark questions: borrow long ones
        q1 += _draw(long_, 5 - len(q1), rng, used_topics)
    module_counts = {}
    long_parts = _draw(long_, 10, rng, used_topics, module_limit=2, module_counts=module_counts)
    if len(long_parts) < 10:  # relax the module limit if the pool is small
        long_parts += _draw(long_, 10 - len(long_parts), rng, used_topics)

    paper = {"Q1": [dict(p, marks=5) for p in q1]}
    for i in range(5):
        paper[f"Q{i + 2}"] = [dict(p, marks=10) for p in long_parts[2 * i:2 * i + 2]]
    return paper


def format_paper(subject, paper):
    lines = [f"MOCK PAPER — {subject.upper()} (MU pattern, 80 marks, 3 hours)",
             "N.B. (1) Question 1 is compulsory. (2) Attempt any three of the remaining.",
             "     Generated from past-paper frequency — practice paper, not a prediction.", ""]
    letters = "abcde"
    for q, parts in paper.items():
        header = "Attempt any FOUR" if q == "Q1" else ""
        lines.append(f"{q}. {header}".rstrip() + "   [20]")
        for letter, part in zip(letters, parts):
            asked = f"asked {part['times_asked']}x" if part["times_asked"] > 1 else "asked once"
            lines.append(f"  {letter}) {part['text']}  [{part['marks']}]  ({asked})")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate an MU-pattern mock paper.")
    parser.add_argument("subject")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    print(format_paper(args.subject, generate_mock_paper(args.subject, args.seed)))
