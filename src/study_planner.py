"""Phase 6, step 18: a day-by-day study plan from days left + topic stats + syllabus.

Usage:  python src/study_planner.py dbms 10 [--hours 3]

Logic (plain Python + SQL, no LLM, so it's predictable and testable):
1. Module weightage = share of all past marks (topic_stats by module).
   Modules never asked still get a minimum, because the syllabus can always ask them.
2. Reserve the end: the last day for revision of the most repeated questions,
   and (if there are 7+ days) the day before for a timed mock paper.
3. Split the remaining days across modules in proportion to weightage
   (largest-remainder rounding, so the days add up exactly).
4. Each module's days list its top topics and its most repeated questions.
"""
import argparse
import json
import math

from llm import PROJECT_ROOT
from tools import most_repeated, topic_stats

MIN_SHARE = 0.05  # every syllabus module gets at least 5% weight


def allocate_days(weights, days):
    """Largest-remainder method: proportional integer days that sum to `days`."""
    total = sum(weights.values())
    exact = {m: days * w / total for m, w in weights.items()}
    result = {m: math.floor(x) for m, x in exact.items()}
    leftover = days - sum(result.values())
    for m in sorted(exact, key=lambda m: exact[m] - result[m], reverse=True)[:leftover]:
        result[m] += 1
    return result


def make_plan(subject, days_left, hours_per_day=3):
    if days_left < 1:
        raise ValueError("days_left must be at least 1")
    syllabus = json.loads((PROJECT_ROOT / "data" / "syllabus" / f"{subject}.json").read_text())
    stats = {r["name"]: r for r in topic_stats(subject, by="module", limit=50)}

    weights = {}
    for module in syllabus["modules"]:
        share = stats[module]["weightage_pct"] / 100 if module in stats else 0
        weights[module] = max(share, MIN_SHARE)

    reserved = []
    if days_left >= 2:
        reserved.append("revision")
    if days_left >= 7:
        reserved.insert(0, "mock")
    study_days = days_left - len(reserved)

    # Fewer days than modules: study the heaviest modules first, rest in revision.
    order = sorted(weights, key=weights.get, reverse=True)
    if study_days < len(order):
        allocation = {m: (1 if i < study_days else 0) for i, m in enumerate(order)}
    else:
        allocation = allocate_days(weights, study_days)

    plan, day = [], 1
    for module in order:
        if not allocation[module]:
            continue
        topics = [r["name"] for r in topic_stats(subject, by="topic", module=module, limit=6)]
        topics += [t for t in syllabus["modules"][module] if t not in topics]
        repeats = [r["canonical_text"][:120] for r in most_repeated(subject, module=module, limit=3)]
        per_day = max(1, math.ceil(len(topics) / allocation[module]))
        for i in range(allocation[module]):
            plan.append({
                "day": day, "module": module,
                "weightage_pct": round(weights[module] * 100, 1),
                "topics": topics[i * per_day:(i + 1) * per_day] or ["Practice past questions"],
                "practice": repeats if i == allocation[module] - 1 else [],
                "hours": hours_per_day,
            })
            day += 1
    for kind in reserved:
        if kind == "mock":
            plan.append({"day": day, "module": "MOCK PAPER", "hours": hours_per_day,
                         "topics": ["Write a full mock paper in 3 hours: python src/mock_paper.py " + subject],
                         "practice": [], "weightage_pct": None})
        else:
            top = [r["canonical_text"][:120] for r in most_repeated(subject, limit=8)]
            plan.append({"day": day, "module": "REVISION", "hours": hours_per_day,
                         "topics": ["Revise formulas/definitions of every module"],
                         "practice": top, "weightage_pct": None})
        day += 1
    return plan


def format_plan(subject, plan):
    lines = [f"STUDY PLAN — {subject.upper()} — {len(plan)} days", ""]
    for d in plan:
        weight = f" ({d['weightage_pct']}% of past marks)" if d["weightage_pct"] else ""
        lines.append(f"Day {d['day']}: {d['module']}{weight}, {d['hours']}h")
        lines += [f"   - {t}" for t in d["topics"]]
        lines += [f"   * practice: {p}" for p in d["practice"]]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Make a study plan.")
    parser.add_argument("subject")
    parser.add_argument("days", type=int)
    parser.add_argument("--hours", type=int, default=3)
    args = parser.parse_args()
    print(format_plan(args.subject, make_plan(args.subject, args.days, args.hours)))
