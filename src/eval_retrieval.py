"""Measure retrieval quality, stage by stage, on a hand-labelled query set.

Usage:  python src/eval_retrieval.py            (writes eval/retrieval_results.json)

eval/retrieval_queries.json: each query lists the ids of the questions that are a
correct answer ("relevant"). "none" queries are about topics never asked: a good
system returns NOTHING for them.

Metrics (over answerable queries):
- Hit@1    : was the first result relevant?
- Hit@5    : was at least one of the top 5 relevant?
- Recall@5 : share of the relevant questions found in the top 5
             (out of min(5, how many exist), so 5/5 is possible)
- MRR      : mean of 1/rank of the first relevant result (1st=1, 2nd=0.5, ...)
- Prec@10  : share of the (up to 10) results shown that are relevant: are we
             showing students junk? (Setups without cut-offs always show 10.)
And for "none" queries: the share that correctly came back empty.

Caveat: the labels were written by reading the stored questions, and the threshold
is tuned on these same queries, so the numbers are optimistic. They are still fair
for COMPARING setups, because every setup is scored on the same labels.
"""
import json
import statistics
import time

from llm import PROJECT_ROOT
from retrieval import (KEEP_SCORE, NO_ANSWER_SCORE, Filters, hybrid_candidates, keyword_text, parse_query,
                       rerank, retrieve)
from tools import hybrid_search as old_hybrid_search

QUERIES = PROJECT_ROOT / "eval" / "retrieval_queries.json"
RESULTS = PROJECT_ROOT / "eval" / "retrieval_results.json"
# BAAI/bge-reranker-base (1 GB) was also tried: lower recall@5 (0.945 vs 0.98+) and
# ~17 s per query on a laptop CPU, so it is left out of the regular run.
MODELS = ["Xenova/ms-marco-MiniLM-L-6-v2", "Xenova/ms-marco-MiniLM-L-12-v2"]
THRESHOLDS = [0, 0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2]


def score(ranked_ids, relevant):
    rel = set(relevant)
    first = next((i for i, x in enumerate(ranked_ids[:10], 1) if x in rel), None)
    return {
        "hit1": float(bool(ranked_ids[:1]) and ranked_ids[0] in rel),
        "hit5": float(any(x in rel for x in ranked_ids[:5])),
        "recall5": len(rel & set(ranked_ids[:5])) / min(5, len(rel)),
        "mrr": 1 / first if first else 0.0,
        "prec10": len(rel & set(ranked_ids[:10])) / len(ranked_ids[:10]) if ranked_ids else 0.0,
    }


def summarise(runs, cases):
    answerable = [r for r, c in zip(runs, cases) if c["relevant"]]
    none = [r for r, c in zip(runs, cases) if not c["relevant"]]
    out = {m: round(statistics.mean(score(r["ids"], c["relevant"])[m]
                                    for r, c in zip(runs, cases) if c["relevant"]), 3)
           for m in ("hit1", "hit5", "recall5", "mrr", "prec10")}
    out["none_empty"] = round(statistics.mean(float(not r["ids"]) for r in none), 3)
    out["avg_ms"] = round(statistics.mean(r["ms"] for r in answerable + none), 1)
    return out


def main():
    cases = json.loads(QUERIES.read_text())
    setups = {}

    def run(name, fn):
        runs = []
        for case in cases:
            t0 = time.perf_counter()
            ids = fn(case["q"])
            runs.append({"ids": ids, "ms": (time.perf_counter() - t0) * 1000})
        setups[name] = {"summary": summarise(runs, cases), "runs": runs}
        print(f"{name:42s} {setups[name]['summary']}")

    # Warm the embedding + reranker models so loading time isn't counted as search time.
    hybrid_candidates("warm up", Filters())
    for model in MODELS:
        rerank("warm up", [{"topic": "t", "text": "warm up"}], model)

    cache = {}  # candidates per (query, filters on/off): computed once, reused by rerankers

    def candidates(q, auto):
        if (q, auto) not in cache:
            clean, f = parse_query(q) if auto else (keyword_text(q) or q, Filters())
            cache[(q, auto)] = (clean, hybrid_candidates(clean, f))
        return cache[(q, auto)]

    run("0. old hybrid_search (before this change)", lambda q: [r["id"] for r in old_hybrid_search(q, k=10)])
    run("1. vector only", lambda q: [r["id"] for r in sorted(
        (r for r in candidates(q, False)[1] if r["vector_rank"]), key=lambda r: r["vector_rank"])])
    run("2. keyword only (full-text)", lambda q: [r["id"] for r in sorted(
        (r for r in candidates(q, False)[1] if r["keyword_rank"]), key=lambda r: r["keyword_rank"])])
    run("3. hybrid (RRF)", lambda q: [r["id"] for r in candidates(q, False)[1]])
    run("4. hybrid + metadata filters", lambda q: [r["id"] for r in candidates(q, True)[1]])

    # Rerank without a threshold first, keeping every score so thresholds can be swept.
    scored = {}
    for model in MODELS:
        short = model.split("/")[1]
        scored[model] = []

        def reranked(q, model=model):
            clean, rows = candidates(q, True)
            out = rerank(clean, [dict(r) for r in rows], model)
            scored[model].append(out)
            return [r["id"] for r in out]
        run(f"5. hybrid + filters + rerank ({short})", reranked)
    # 6 = what retrieve() actually ships: rerank + no-answer gate, timed end to end.
    run(f"6. as shipped (cut-offs {NO_ANSWER_SCORE}/{KEEP_SCORE})",
        lambda q: [r["id"] for r in retrieve(q, k=10)["results"]])

    # Threshold sweep for the no-answer gate (judges only the TOP score): higher =
    # more "nothing found" for unasked topics, but more real queries wrongly emptied.
    sweep = {}
    for model in MODELS:
        sweep[model] = []
        for t in THRESHOLDS:
            runs = [{"ids": [r["id"] for r in rows] if rows and rows[0]["rerank_score"] >= t else [],
                     "ms": 0} for rows in scored[model]]
            s = summarise(runs, cases)
            sweep[model].append({"threshold": t, **{k: s[k] for k in ("hit5", "recall5", "none_empty")}})
        print(f"\nthreshold sweep {model}:")
        for row in sweep[model]:
            print("  ", row)

    RESULTS.write_text(json.dumps(
        {"summary": {k: v["summary"] for k, v in setups.items()}, "threshold_sweep": sweep,
         "per_query": [{"q": c["q"], **{k: v["runs"][i]["ids"][:5] for k, v in setups.items()}}
                       for i, c in enumerate(cases)]}, indent=1))
    print(f"\nSaved -> {RESULTS.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
