"""Step 4: tag every sub-question with module / topic / subtopic / type using the LLM.

Usage:  python src/tag_questions.py dbms             (or aoa / os)
        python src/tag_questions.py dbms --refresh   (re-tag everything)

Input : data/processed/<subject>_split.json   (from split_questions.py)
        data/syllabus/<subject>.json          (allowed modules + topics)
Output: data/processed/<subject>_tagged.json

Why give the LLM a fixed module/topic list?  Later we COUNT questions per topic.
If the LLM could invent names, "Normalization", "Normal Forms" and "1NF/2NF/3NF"
would be counted as three different topics. A closed list keeps counts correct.

Why validate?  The LLM can still return a module that doesn't exist, a topic from
the wrong module, or a type we didn't allow. We check every value and retry once
with the error message; anything still invalid is marked "needs_review".
"""
import argparse
import json
import sys

from llm import PROJECT_ROOT, chat_json

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
SYLLABUS_DIR = PROJECT_ROOT / "data" / "syllabus"

ALLOWED_TYPES = {"theory", "numerical", "diagram", "compare"}
BATCH_SIZE = 8  # questions per request: fewer calls, but small enough to stay under limits


def build_prompt(syllabus, batch):
    """Create the instruction + the questions to tag."""
    module_lines = []
    for module, topics in syllabus["modules"].items():
        module_lines.append(f"{module}")
        module_lines += [f"   - {topic}" for topic in topics]

    questions = "\n".join(
        f'ID {q["id"]} ({q["marks"]} marks): {q["text"][:600]}' for q in batch
    )
    return f"""You are classifying Mumbai University {syllabus["subject"].upper()} exam questions.

ALLOWED MODULES AND TOPICS (use these strings EXACTLY):
{chr(10).join(module_lines)}

For each question return:
- module: one module name from the list, copied exactly
- topic: one topic listed UNDER that module, copied exactly
- subtopic: a short free-text phrase (2-6 words) naming the specific concept asked
- type: one of
    theory    = explain / define / describe / write notes / write an algorithm
    numerical = apply a method to GIVEN data: solve, compute, trace, sort these numbers,
                write SQL for a given schema, draw a precedence graph for a given schedule
    diagram   = the main task is to DESIGN or DRAW a diagram for a scenario (e.g. ER/EER design)
    compare   = compare / differentiate / distinguish between things
If a question spans several topics, choose the one most of the marks depend on.

Return JSON only:
{{"tags": [{{"id": "...", "module": "...", "topic": "...", "subtopic": "...", "type": "..."}}]}}

QUESTIONS:
{questions}"""


def check_tag(tag, syllabus):
    """Return an error message if the tag is invalid, else None."""
    modules = syllabus["modules"]
    module = tag.get("module")
    if module not in modules:
        # Accept "M3" or a lowercase variant if it identifies exactly one module.
        matches = [m for m in modules if m.lower().startswith(str(module).lower().split(" ")[0])]
        if len(matches) != 1:
            return f"module {module!r} is not in the allowed list"
        tag["module"] = module = matches[0]
    topics = {t.lower(): t for t in modules[module]}
    topic = str(tag.get("topic", "")).strip()
    if topic.lower() not in topics:
        return f"topic {topic!r} is not listed under {module!r}"
    tag["topic"] = topics[topic.lower()]  # fix capitalisation to the official spelling
    if tag.get("type") not in ALLOWED_TYPES:
        return f"type {tag.get('type')!r} must be one of {sorted(ALLOWED_TYPES)}"
    if not str(tag.get("subtopic", "")).strip():
        return "subtopic is empty"
    return None


def tag_batch(syllabus, batch):
    """Tag one batch. Returns {id: tag_dict} with a 'tag_status' on each."""
    messages = [{"role": "user", "content": build_prompt(syllabus, batch)}]
    reply = chat_json(messages)
    tags = {t.get("id"): t for t in reply.get("tags", []) if isinstance(t, dict)}

    results, errors = {}, {}
    for question in batch:
        tag = tags.get(question["id"])
        error = "missing from reply" if tag is None else check_tag(tag, syllabus)
        if error:
            errors[question["id"]] = error
        else:
            results[question["id"]] = {**tag, "tag_status": "ok"}

    if errors:
        # One retry for the failed questions, telling the model exactly what was wrong.
        retry_batch = [q for q in batch if q["id"] in errors]
        feedback = "\n".join(f"- {qid}: {err}" for qid, err in errors.items())
        messages = [
            {"role": "user", "content": build_prompt(syllabus, retry_batch)},
            {"role": "user", "content": "Your previous answer had these errors, fix them:\n" + feedback},
        ]
        reply = chat_json(messages)
        retry_tags = {t.get("id"): t for t in reply.get("tags", []) if isinstance(t, dict)}
        for question in retry_batch:
            tag = retry_tags.get(question["id"]) or {}
            error = check_tag(tag, syllabus) if tag else "missing from reply"
            status = "ok" if error is None else "needs_review"
            results[question["id"]] = {
                "module": tag.get("module"), "topic": tag.get("topic"),
                "subtopic": tag.get("subtopic"), "type": tag.get("type"),
                "tag_status": status, **({"tag_error": error} if error else {}),
            }
    return results


def main(subject, refresh=False):
    split_file = PROCESSED_DIR / f"{subject}_split.json"
    syllabus_file = SYLLABUS_DIR / f"{subject}.json"
    out_file = PROCESSED_DIR / f"{subject}_tagged.json"
    for needed in (split_file, syllabus_file):
        if not needed.exists():
            sys.exit(f"Missing {needed.relative_to(PROJECT_ROOT)}")

    questions = json.loads(split_file.read_text())
    syllabus = json.loads(syllabus_file.read_text())

    # Resume: keep tags from a previous run (unless --refresh), only tag what's new.
    done = {}
    if out_file.exists() and not refresh:
        old = {q["id"]: q for q in json.loads(out_file.read_text()) if q.get("tag_status") == "ok"}
        for q in questions:  # keep the old TAGS but the latest marks/text; re-tag if text changed
            if q["id"] in old and old[q["id"]]["text"] == q["text"]:
                tags = {k: old[q["id"]][k] for k in ("module", "topic", "subtopic", "type", "tag_status")}
                done[q["id"]] = {**q, **tags}
    todo = [q for q in questions if q["id"] not in done]
    print(f"{len(questions)} questions, {len(done)} already tagged, {len(todo)} to tag")

    tag_fields = ("module", "topic", "subtopic", "type", "tag_status", "tag_error")
    for start in range(0, len(todo), BATCH_SIZE):
        batch = todo[start:start + BATCH_SIZE]
        print(f"  tagging {start + 1}-{start + len(batch)} of {len(todo)}", flush=True)
        for qid, tag in tag_batch(syllabus, batch).items():
            question = next(q for q in batch if q["id"] == qid)
            done[qid] = {**question, **{k: tag[k] for k in tag_fields if k in tag}}
        # Save after every batch, so a crash never loses finished work.
        ordered = [done[q["id"]] for q in questions if q["id"] in done]
        out_file.write_text(json.dumps(ordered, indent=2, ensure_ascii=False))

    ordered = [done[q["id"]] for q in questions if q["id"] in done]
    out_file.write_text(json.dumps(ordered, indent=2, ensure_ascii=False))
    tagged = ordered
    review = [q for q in tagged if q["tag_status"] != "ok"]
    print(f"\nSaved {len(tagged)} -> {out_file.relative_to(PROJECT_ROOT)}")
    print(f"Needs review: {len(review)}")
    for q in review:
        print(f"   - {q['id']}: {q.get('tag_error')}")

    print("\nQuestions per module:")
    for module in syllabus["modules"]:
        count = sum(1 for q in tagged if q.get("module") == module)
        print(f"   {count:>3}  {module}")
    print("Questions per type:")
    for qtype in sorted(ALLOWED_TYPES):
        print(f"   {sum(1 for q in tagged if q.get('type') == qtype):>3}  {qtype}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Tag questions with module/topic/type.")
    parser.add_argument("subject", help="e.g. dbms")
    parser.add_argument("--refresh", action="store_true", help="re-tag everything")
    args = parser.parse_args()
    main(args.subject, refresh=args.refresh)
