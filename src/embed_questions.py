"""Step 8a: compute an embedding for every question that doesn't have one yet.

Usage:  python src/embed_questions.py

An embedding is a list of 384 numbers that represents the MEANING of the text.
Questions that ask the same thing get vectors that point in nearly the same
direction, even if the wording differs. pgvector compares them with cosine distance.
"""
from db import connect, embed_passages


def main():
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, text FROM questions WHERE embedding IS NULL ORDER BY id"
        ).fetchall()
        if not rows:
            print("All questions already have embeddings.")
            return
        print(f"Embedding {len(rows)} questions (runs locally on CPU)...")
        vectors = embed_passages(r["text"] for r in rows)
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE questions SET embedding = %s WHERE id = %s",
                [(vector, row["id"]) for vector, row in zip(vectors, rows)],
            )
    print(f"Stored {len(rows)} embeddings.")


if __name__ == "__main__":
    main()
