"""Phase 7, step 19: evaluate the agent on a fixed set of test queries.

Usage:  python src/eval.py [--limit N]

For every case in eval/queries.json we run the agent and measure:
- ROUTE accuracy : did the router pick the expected route?
- FIELD accuracy : did it extract the expected subject / metric?
- CORRECTNESS    : a check that depends on the route
    count   -> the tool returned rows AND the reply mentions the top row
               (so the writer didn't ignore or change the data)
    search  -> the expected syllabus topic is among the top-5 results' topics
    explain -> the reply is labelled AI-generated and its length fits the marks
    chat    -> route is enough
Results are saved to eval/results.json so you can compare runs after changing prompts.
"""
import argparse
import json
import re
import uuid

from agent import graph
from langchain_core.messages import HumanMessage
from llm import PROJECT_ROOT


def run_case(case):
    """Run one case (single question or multi-turn conversation). Returns final state."""
    thread = {"configurable": {"thread_id": str(uuid.uuid4())}}
    turns = case.get("conversation") or [case["q"]]
    state = None
    for turn in turns:
        state = graph.invoke({"messages": [HumanMessage(turn)]}, config=thread)
    return state


def _plain(text):
    """Lowercase, with fancy hyphens (which LLMs like to use) turned into '-'."""
    return re.sub("[\u2010-\u2014]", "-", text).lower()


def correctness(case, state):
    route, reply = state["route"]["route"], state["messages"][-1].content
    rows = (state.get("result") or {}).get("rows") or []
    if case["route"] == "count":
        if not rows:
            return False, "tool returned no rows"
        top = rows[0]
        key = str(top.get("name") or top.get("canonical_text") or top.get("subject") or "")
        probe = key.split(" ")[0] if key[:1] == "M" and key[1:2].isdigit() else key[:25]
        # The writer may paraphrase a question, so its topic name also counts.
        probes = [probe] + ([top["topic"]] if top.get("topic") else [])
        ok = any(_plain(x) in _plain(reply) for x in probes)
        return ok, "" if ok else f"reply doesn't mention top row {probe!r}"
    if case["route"] == "search":
        topics = [r.get("topic") for r in rows[:5]]
        ok = case["expect_topic"] in topics
        return ok, "" if ok else f"expected topic not in top-5 {topics}"
    if case["route"] == "explain":
        words = len(reply.split())
        low, high = (80, 400) if case.get("marks") == 5 else (150, 900)
        ok = "AI-generated" in reply and low <= words <= high
        return ok, "" if ok else f"{words} words, label={'AI-generated' in reply}"
    return route == "chat", ""


def main(limit=None):
    cases = json.loads((PROJECT_ROOT / "eval" / "queries.json").read_text())[:limit]
    results = []
    for i, case in enumerate(cases, 1):
        label = case.get("q") or " -> ".join(case["conversation"])
        try:
            state = run_case(case)
            got = state["route"]
            route_ok = got["route"] == case["route"]
            fields_ok = all(got.get(f) == case[f] for f in ("subject", "metric") if f in case)
            correct, why = correctness(case, state) if route_ok else (False, "wrong route")
        except Exception as error:  # a crash counts as a failure, but the eval continues
            got, route_ok, fields_ok, correct, why = {}, False, False, False, f"error: {error}"
        results.append({"case": label, "expected": case, "got": got, "route_ok": route_ok,
                        "fields_ok": fields_ok, "correct": correct, "note": why})
        mark = "PASS" if route_ok and fields_ok and correct else "FAIL"
        print(f"[{i:>2}/{len(cases)}] {mark}  {label[:60]:<60} {why}", flush=True)

    n = len(results)
    summary = {
        "cases": n,
        "route_accuracy": round(sum(r["route_ok"] for r in results) / n, 3),
        "field_accuracy": round(sum(r["fields_ok"] for r in results) / n, 3),
        "correctness": round(sum(r["correct"] for r in results) / n, 3),
    }
    for route in ("count", "search", "explain", "chat"):
        subset = [r for r in results if r["expected"]["route"] == route]
        if subset:
            summary[f"{route}_pass"] = f"{sum(r['correct'] and r['fields_ok'] for r in subset)}/{len(subset)}"
    (PROJECT_ROOT / "eval" / "results.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2, default=str))
    print("\n" + json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate the agent.")
    parser.add_argument("--limit", type=int, default=None)
    main(parser.parse_args().limit)
