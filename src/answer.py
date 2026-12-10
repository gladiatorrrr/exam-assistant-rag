"""Phase 6, step 16: generate a model answer sized to the marks (5 vs 10).

Usage:  python src/answer.py dbms 10 "Explain ACID properties with examples"

"Grounded where possible": we can't ground in a textbook (we don't store one),
so we ground in what we DO have: the syllabus topic and how MU has phrased
similar questions before. The answer is always labelled as AI-generated.
"""
import sys

from llm import chat_text

LENGTH_GUIDE = {
    5: "about 150-200 words: a 1-line definition, 4-5 key points, one small example",
    10: ("about 350-450 words: short introduction, the main explanation with headings or "
         "numbered points, a worked example, a simple text/ASCII diagram if it helps, "
         "and a 1-2 line conclusion"),
}
LABEL = "AI-generated model answer — check it against your notes/textbook."


def size_for(marks):
    """Pick the closest length guide (2 -> 5-mark style, 20 -> 10-mark style)."""
    return LENGTH_GUIDE[5] if float(marks) <= 6 else LENGTH_GUIDE[10]


def generate_answer(question, marks, subject, similar=None, topic=None):
    """Return a labelled answer string. `similar` = past questions (dicts with 'text')."""
    context = ""
    if topic:
        context += f"\nSyllabus topic: {topic}"
    if similar:
        context += "\nHow this has been asked in past MU papers:\n" + "\n".join(
            f"- ({q['year']} {q['session']}, {q['marks']} marks) {q['text'][:200]}" for q in similar[:3])
    prompt = f"""You are an experienced Mumbai University {subject.upper()} teacher.
Write an exam answer for a {marks}-mark question, {size_for(marks)}.
Write the way a top student would in the exam: clear, structured, accurate, no fluff.
If the question gives data (numbers, a schema, a graph), solve it step by step.{context}

QUESTION: {question}"""
    body = chat_text([{"role": "user", "content": prompt}], max_tokens=2500)
    return f"[{LABEL} Sized for {marks} marks]\n\n{body}"


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit('Usage: python src/answer.py <subject> <marks> "<question>"')
    print(generate_answer(sys.argv[3], int(sys.argv[2]), sys.argv[1]))
