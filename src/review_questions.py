"""Step 5: manual review + cleanup of the tagged questions.

Usage:  python src/review_questions.py dbms

What it does:
1. Runs sanity checks and prints anything suspicious:
   - tags marked needs_review
   - a main question whose parts add up to less than 20 marks (a part is probably missing)
   - a paper that is missing one of Q1..Q6
2. Writes data/processed/<subject>_review.csv  -> open it in a spreadsheet and read it.
3. Applies YOUR corrections from data/review/<subject>_corrections.json and writes the
   final clean file data/processed/<subject>_final.json.

Why a separate corrections file instead of editing the JSON by hand?
The generated files can be rebuilt any time (new prompt, new model...). If you edited
them directly, a rebuild would silently wipe your fixes. Corrections live in their own
small, human-written file that is committed to git, and are re-applied after every rebuild.

Corrections file format:
{
  "dbms_2024_may_Q1b": {"type": "numerical"},
  "dbms_2023_may_Q6e": {"topic": "Types of Attributes", "module": "M2 Entity-Relationship Data Model"},
  "dbms_2025_may_Q9z": {"delete": true},
  "aoa_2024_may_Q6b": {"add_like": "aoa_2024_may_Q6a", "q_no": "Q6b", "text": "...", ...}
}
"""
import csv
import json
import sys
from collections import defaultdict

from llm import PROJECT_ROOT

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
REVIEW_DIR = PROJECT_ROOT / "data" / "review"
SYLLABUS_DIR = PROJECT_ROOT / "data" / "syllabus"
EDITABLE = {"module", "topic", "subtopic", "type", "marks", "text", "q_no"}


def sanity_checks(questions):
    """Print warnings about likely extraction or tagging mistakes."""
    warnings = []
    by_paper = defaultdict(lambda: defaultdict(float))
    for q in questions:
        if q.get("tag_status") != "ok":
            warnings.append(f"{q['id']}: tag needs review ({q.get('tag_error')})")
        paper = q["id"].rsplit("_Q", 1)[0]
        if not q["is_or_option"]:
            by_paper[paper][int(q["q_no"][1])] += q["marks"]

    for paper, totals in sorted(by_paper.items()):
        for n in range(1, 7):
            if n not in totals:
                warnings.append(f"{paper}: Q{n} missing entirely")
            elif totals[n] < 20:
                warnings.append(f"{paper}: Q{n} parts add up to {totals[n]:g} marks (< 20)")
    return warnings


def apply_corrections(questions, corrections, syllabus):
    """Return the corrected list. Invalid corrections stop the script with a clear error."""
    by_id = {q["id"]: dict(q) for q in questions}
    for qid, change in corrections.items():
        if "add_like" in change:  # a question the LLM missed: copy a sibling, then edit it
            change = dict(change)
            sibling = change.pop("add_like")
            if sibling not in by_id:
                sys.exit(f"{qid}: add_like refers to unknown id {sibling!r}")
            by_id[qid] = {**by_id[sibling], "id": qid}
        if qid not in by_id:
            sys.exit(f"Correction for unknown id {qid!r}")
        if change.get("delete"):
            del by_id[qid]
            continue
        unknown = set(change) - EDITABLE
        if unknown:
            sys.exit(f"{qid}: can't edit fields {sorted(unknown)}")
        by_id[qid].update(change)
        q = by_id[qid]
        if q["module"] not in syllabus["modules"] or q["topic"] not in syllabus["modules"][q["module"]]:
            sys.exit(f"{qid}: module/topic after correction is not in the syllabus")
        q["tag_status"] = "ok"
        q.pop("tag_error", None)
        q["reviewed"] = True
    return list(by_id.values())


def write_review_csv(questions, path):
    columns = ["id", "q_no", "marks", "module", "topic", "subtopic", "type", "tag_status", "text"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for q in questions:
            writer.writerow({**q, "text": q["text"].replace("\n", " ")[:300]})


def main(subject):
    tagged_file = PROCESSED_DIR / f"{subject}_tagged.json"
    if not tagged_file.exists():
        sys.exit(f"Run tag_questions.py {subject} first")
    questions = json.loads(tagged_file.read_text())
    syllabus = json.loads((SYLLABUS_DIR / f"{subject}.json").read_text())

    corrections_file = REVIEW_DIR / f"{subject}_corrections.json"
    corrections = json.loads(corrections_file.read_text()) if corrections_file.exists() else {}
    final = apply_corrections(questions, corrections, syllabus)

    warnings = sanity_checks(final)
    print(f"{len(final)} questions after {len(corrections)} corrections")
    print(f"Warnings: {len(warnings)}")
    for w in warnings:
        print(f"   - {w}")

    csv_file = PROCESSED_DIR / f"{subject}_review.csv"
    write_review_csv(final, csv_file)
    final_file = PROCESSED_DIR / f"{subject}_final.json"
    final_file.write_text(json.dumps(final, indent=2, ensure_ascii=False))
    print(f"\nReview sheet : {csv_file.relative_to(PROJECT_ROOT)}")
    print(f"Final data   : {final_file.relative_to(PROJECT_ROOT)}")
    if not corrections_file.exists():
        print(f"(No corrections yet. Add fixes to {corrections_file.relative_to(PROJECT_ROOT)})")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python src/review_questions.py <subject>")
    main(sys.argv[1])
