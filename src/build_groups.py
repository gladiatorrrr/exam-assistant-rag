"""Step 8b: find repeated questions and link them with group_id.

Usage:  python src/build_groups.py dbms [--threshold 0.85]

Three stages, from cheap to careful:
 1. EMBEDDINGS find candidate pairs: questions from different papers whose
    cosine similarity is above the threshold. Fast, but similar != same
    ("Explain 2PL" vs "Explain timestamp protocol" can score high).
 2. The LLM CONFIRMS each candidate: "would these two need the same answer?"
 3. YOU review: data/review/<subject>_duplicate_pairs.json lists every pair with
    the LLM's verdict. Set "approved" to true/false to override the LLM, then
    re-run; your decisions are kept across runs.

Then groups are built with union-find: if A=B and B=C, then A, B, C share one group.
Every question gets a group (a question asked once is a group of one), so
"how many times was this asked" is simply the size of its group.
"""
import argparse
import json

from db import connect
from llm import PROJECT_ROOT, chat_json

REVIEW_DIR = PROJECT_ROOT / "data" / "review"
PAIRS_PER_CALL = 10

CANDIDATES_SQL = """
SELECT a.id AS id_a, b.id AS id_b, a.text AS text_a, b.text AS text_b,
       1 - (a.embedding <=> b.embedding) AS similarity   -- <=> is cosine DISTANCE
FROM questions a
JOIN questions b
  ON a.subject = b.subject
 AND a.id < b.id                       -- each pair once, never a question with itself
 AND a.source_file <> b.source_file    -- repeats are across papers
WHERE a.subject = %s
  AND 1 - (a.embedding <=> b.embedding) >= %s
ORDER BY similarity DESC
"""


def confirm_with_llm(pairs):
    """Ask the LLM whether each pair is the same question. Returns {index: (same, reason)}."""
    listing = "\n\n".join(
        f"PAIR {i}\nA: {p['text_a'][:400]}\nB: {p['text_b'][:400]}" for i, p in enumerate(pairs)
    )
    prompt = f"""Below are pairs of university exam questions. For each pair decide whether
they are the SAME question: a student could submit essentially the same answer to both.
Small wording differences, different example data in the same kind of numerical, or one
asking slightly more (e.g. "explain 1NF, 2NF, 3NF" vs "explain 1NF, 2NF, 3NF and BCNF")
still count as the same. Different concepts or a clearly different task are NOT the same.

Return JSON only: {{"verdicts": [{{"pair": 0, "same": true, "reason": "short reason"}}]}}

{listing}"""
    reply = chat_json([{"role": "user", "content": prompt}])
    return {
        int(v["pair"]): (bool(v.get("same")), str(v.get("reason", "")))
        for v in reply.get("verdicts", [])
        if str(v.get("pair", "")).isdigit()
    }


def find_and_confirm(conn, subject, threshold, review_file):
    """Stages 1+2, merged with earlier decisions stored in the review file."""
    old = {}
    if review_file.exists():
        old = {(p["id_a"], p["id_b"]): p for p in json.loads(review_file.read_text())}

    candidates = conn.execute(CANDIDATES_SQL, (subject, threshold)).fetchall()
    print(f"{len(candidates)} candidate pairs with similarity >= {threshold}")

    pairs, todo = [], []
    for c in candidates:
        key = (c["id_a"], c["id_b"])
        if key in old and old[key].get("llm_same") is not None:
            pairs.append(old[key])  # already judged: keep verdict + your approval
        else:
            todo.append({
                "id_a": c["id_a"], "id_b": c["id_b"],
                "similarity": round(float(c["similarity"]), 3),
                "text_a": c["text_a"], "text_b": c["text_b"],
                "llm_same": None, "llm_reason": "", "approved": None,
            })

    for start in range(0, len(todo), PAIRS_PER_CALL):
        chunk = todo[start:start + PAIRS_PER_CALL]
        print(f"  LLM checking pairs {start + 1}-{start + len(chunk)} of {len(todo)}", flush=True)
        verdicts = confirm_with_llm(chunk)
        for i, pair in enumerate(chunk):
            if i in verdicts:
                pair["llm_same"], pair["llm_reason"] = verdicts[i]
        pairs += chunk

    pairs.sort(key=lambda p: -p["similarity"])
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    review_file.write_text(json.dumps(pairs, indent=2, ensure_ascii=False))
    return pairs


def build_groups(conn, subject, pairs):
    """Union-find over confirmed pairs, then write question_groups + group_id."""
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM questions WHERE subject = %s ORDER BY id", (subject,))]
    parent = {qid: qid for qid in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]  # path halving keeps the trees flat
            x = parent[x]
        return x

    confirmed = 0
    for p in pairs:
        same = p["approved"] if p["approved"] is not None else p["llm_same"]
        if same and p["id_a"] in parent and p["id_b"] in parent:
            parent[find(p["id_a"])] = find(p["id_b"])
            confirmed += 1

    groups = {}
    for qid in ids:
        groups.setdefault(find(qid), []).append(qid)

    texts = {r["id"]: (r["text"], r["year"], r["session"]) for r in conn.execute(
        "SELECT id, text, year, session FROM questions WHERE subject = %s", (subject,))}
    with conn.cursor() as cur:
        cur.execute("UPDATE questions SET group_id = NULL WHERE subject = %s", (subject,))
        cur.execute("DELETE FROM question_groups WHERE subject = %s", (subject,))
        for members in groups.values():
            # Canonical wording = the most recent occurrence (latest year, December > May).
            latest = max(members, key=lambda m: (texts[m][1], texts[m][2] == "december"))
            cur.execute(
                "INSERT INTO question_groups (subject, canonical_text) VALUES (%s, %s) RETURNING id",
                (subject, texts[latest][0]),
            )
            group_id = cur.fetchone()["id"]
            cur.execute("UPDATE questions SET group_id = %s WHERE id = ANY(%s)", (group_id, members))

    repeated = [g for g in groups.values() if len(g) > 1]
    print(f"{confirmed} confirmed pairs -> {len(groups)} groups, "
          f"{len(repeated)} of them repeated (asked 2+ times)")


def main(subject, threshold):
    review_file = REVIEW_DIR / f"{subject}_duplicate_pairs.json"
    with connect() as conn:
        missing = conn.execute(
            "SELECT count(*) AS n FROM questions WHERE subject = %s AND embedding IS NULL",
            (subject,)).fetchone()["n"]
        if missing:
            raise SystemExit(f"{missing} questions have no embedding: run embed_questions.py first")
        pairs = find_and_confirm(conn, subject, threshold, review_file)
        build_groups(conn, subject, pairs)
    print(f"Review/override decisions in {review_file.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Group repeated questions.")
    parser.add_argument("subject")
    parser.add_argument("--threshold", type=float, default=0.85)
    args = parser.parse_args()
    main(args.subject, args.threshold)
