"""Step 3: split every exam paper of a subject into one record per sub-question.

Usage:  python src/split_questions.py dbms             (or aoa / os)
        python src/split_questions.py dbms --refresh   (ignore cached LLM replies)

Why an LLM and not regex?  Step 2 showed the PDFs are scans or watermark-scrambled,
so there is no clean text for regex to work on. A vision LLM reads the page IMAGES
and transcribes them as JSON. Our code then does the bookkeeping (q_no format,
inferred marks, OR options) and VALIDATES everything, because LLM output can be wrong.

Why page by page?  Groq's free tier allows ~1000 output tokens per request/minute,
and a whole paper needs more. Each request transcribes ONE page (with the previous
page attached as context). Text that continues a part from the previous page is
marked "cont" and our code glues it back on, so no question is ever split.

Output: data/processed/<subject>_split.json
"""
import argparse
import json
import re
import sys

import pdfplumber

from llm import PROJECT_ROOT, VISION_MODEL, chat_json, image_to_data_url

RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
CACHE_DIR = PROCESSED_DIR / "llm_cache"

# ---------------------------------------------------------------------------
# 1. Metadata from the file name (regex)
# ---------------------------------------------------------------------------
# Real names look like:
#   be_computer-engineering_semester-4_2024_may_database-management-systemrev-2019-c-scheme.pdf
LONG_NAME = re.compile(
    r"semester-(?P<semester>\d+)"      # 'semester-' then one or more digits  -> 4
    r"_(?P<year>\d{4})"                # '_' then exactly 4 digits            -> 2024
    r"_(?P<session>may|december)"      # '_' then 'may' OR 'december'
    r"_(?P<slug>[a-z-]+?)"             # '_' then letters/hyphens, as FEW as possible
    r"rev-\d{4}"                       # ...until 'rev-' + 4 digits           -> rev-2019
)
# Short names, as in the original plan:  dbms_2024_may.pdf
SHORT_NAME = re.compile(
    r"^(?P<subject>[a-z]+)_(?P<year>\d{4})_(?P<session>may|dec(?:ember)?)\.pdf$"
)
SLUG_TO_SUBJECT = {
    "database-management-system": "dbms",
    "analysis-of-algorithm": "aoa",
    "operating-system": "os",
}


def parse_filename(filename):
    """Return {'subject', 'year', 'session'} from a paper's file name, or None."""
    match = LONG_NAME.search(filename)
    if match:
        return {
            "subject": SLUG_TO_SUBJECT.get(match["slug"], match["slug"]),
            "year": int(match["year"]),
            "session": match["session"],
        }
    match = SHORT_NAME.match(filename)
    if match:
        session = "december" if match["session"].startswith("dec") else "may"
        return {"subject": match["subject"], "year": int(match["year"]), "session": session}
    return None


# ---------------------------------------------------------------------------
# 2. Ask the vision LLM to transcribe one page
# ---------------------------------------------------------------------------
PROMPT = """You are transcribing a Mumbai University exam question paper from page images.
Transcribe EVERYTHING on the CURRENT PAGE. The PREVIOUS PAGE is context only: use it
to know which main question the parts at the top of the current page belong to
(e.g. a "b)" at the top may belong to Q3), but do not transcribe it.
If the top of the current page CONTINUES a part that started on the previous page,
output that text as a part with the same "q" and "p" plus "cont": true, containing
ONLY the continuation text.

Return JSON in exactly this shape (keep it compact):
{"questions": [
  {"q": 1, "instruction": "Attempt any FOUR", "total": 20,
   "parts": [{"p": "a", "m": 5, "t": "Explain ..."}]}
]}

Rules:
- q = main question number. p = sub-part label as printed ("a", "b" ...), "" if the
  question has no parts. Numbered MCQ items use "1", "2" ...
- m = marks printed for that part, or null if marks are only printed for the whole group.
- instruction = instruction printed for the main question ("Attempt any FOUR",
  "Solve any two"...), or "". total = the main question's total marks, or null.
- NEVER split one part into pieces: roman-numeral items (i, ii, iii), SQL query lists,
  MCQ options, tables and graphs stay INSIDE that part's text "t".
- If the paper offers OR alternatives, give each alternative as its own part with the
  same label and add "or": true.
- t = exact wording. Tables as compact Markdown. For a diagram/graph write
  "[Diagram: ...]" with the essential facts only (nodes, edges with weights,
  entities/attributes).
- IGNORE watermarks, website names, stamps, page numbers, paper codes, handwritten
  notes, and the general N.B. instructions at the top.
Reply with JSON only."""


def pdf_to_images(pdf_path):
    """Render every page twice: sharp (to transcribe) and small (as context)."""
    with pdfplumber.open(pdf_path) as pdf:
        sharp = [page.to_image(resolution=150).original for page in pdf.pages]
        small = [page.to_image(resolution=90).original for page in pdf.pages]
    return sharp, small


def transcribe_page(sharp, small, index):
    """Ask the LLM for everything on page `index` (0-based)."""
    content = [{"type": "text", "text": PROMPT}]

    def add(label, image):
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": image_to_data_url(image)}})

    if index > 0:
        add("PREVIOUS PAGE (context only, do not transcribe):", small[index - 1])
    add("CURRENT PAGE (transcribe everything):", sharp[index])

    return chat_json([{"role": "user", "content": content}], model=VISION_MODEL).get("questions", [])


def ask_llm_for_paper(pdf_path, refresh=False):
    """Return a list of (page_number, question_group) for the whole paper. Cached per page."""
    sharp, small = pdf_to_images(pdf_path)
    groups = []
    for index in range(len(sharp)):
        cache_file = CACHE_DIR / f"{pdf_path.stem}_p{index + 1}.json"
        if cache_file.exists() and not refresh:
            page_groups = json.loads(cache_file.read_text())
        else:
            print(f"      asking LLM: page {index + 1}/{len(sharp)}", flush=True)
            page_groups = transcribe_page(sharp, small, index)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(page_groups, indent=2, ensure_ascii=False))
        groups.extend((index + 1, group) for group in page_groups)
    return groups


# ---------------------------------------------------------------------------
# 3. Bookkeeping + validation in code (never trust the LLM blindly)
# ---------------------------------------------------------------------------
Q_NO = re.compile(r"^Q[1-9]([a-h]|\.\d{1,2})?$")                 # Q1, Q1a, Q1.3
ANY_N = re.compile(r"any\s+(\d+|one|two|three|four|five|six)\b", re.IGNORECASE)
WORD_TO_NUMBER = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def make_q_no(q, p):
    """Build 'Q1a' / 'Q6' / 'Q1.3' from the main number and the part label."""
    part = re.sub(r"[^A-Za-z0-9]", "", str(p or ""))  # drop brackets/dots: '(A)' -> 'A'
    if part.isdigit():
        return f"Q{q}.{part}"
    return f"Q{q}{part.lower()}"


def infer_marks(instruction, total, part_count):
    """Marks per part when only the group total is printed.
    'Attempt any FOUR' with total 20 -> 20 / 4 = 5.  Otherwise split equally."""
    if not total:
        return None
    match = ANY_N.search(instruction or "")
    if match:
        word = match.group(1).lower()
        n = int(word) if word.isdigit() else WORD_TO_NUMBER[word]
    else:
        n = part_count
    return total / n if n else None


def build_records(meta, paper_id, source_file, groups, problems):
    """Turn the LLM's groups into validated, flat sub-question records."""
    # Merge groups for the same main question (a question can span two pages).
    by_q = {}
    for page, group in groups:
        try:
            q = int(group.get("q"))
        except (TypeError, ValueError):
            problems.append(f"{paper_id} p{page}: question without a number, skipped")
            continue
        merged = by_q.setdefault(q, {"instruction": "", "total": None, "parts": []})
        merged["instruction"] = merged["instruction"] or str(group.get("instruction") or "")
        merged["total"] = merged["total"] or group.get("total")
        merged["parts"] += [(page, part) for part in group.get("parts", [])]

    records, by_id = [], {}
    for q in sorted(by_q):
        info = by_q[q]
        # Used when a part has no marks of its own. Every MU main question is worth 20,
        # so a "total" below 20 is really the marks of ONE part that the LLM misread.
        labels = {make_q_no(q, part.get("p")) for _, part in info["parts"]}
        total = float(info["total"] or 20)
        if total < 20 and len(labels) > 1 and not ANY_N.search(info["instruction"]):
            fallback = total
        else:
            fallback = infer_marks(info["instruction"], total, len(labels))
        for page, part in info["parts"]:
            q_no = make_q_no(q, part.get("p"))
            text = str(part.get("t") or "").strip()
            record_id = f"{paper_id}_{q_no}"

            if part.get("cont"):
                # Continuation from the previous page: glue it onto the existing part.
                # (Checked BEFORE marks validation: continuations rarely repeat the marks.)
                if record_id in by_id and text:
                    by_id[record_id]["text"] += "\n" + text
                    continue
                # Nothing to continue: the LLM mislabelled a NEW part. Keep it as one.
                problems.append(f"{paper_id} p{page}: {q_no} marked 'cont' but is new, kept")

            marks, inferred = part.get("m"), False
            if marks in (None, ""):
                marks, inferred = fallback, True

            # --- validation ---
            if not Q_NO.match(q_no):
                problems.append(f"{paper_id} p{page}: bad q_no {q_no!r}")
                continue
            try:
                marks = float(marks)
            except (TypeError, ValueError):
                problems.append(f"{paper_id} {q_no}: marks unknown ({part.get('m')!r})")
                continue
            if not 1 <= marks <= 20:
                problems.append(f"{paper_id} {q_no}: marks out of range ({marks})")
                continue
            if not re.search(r"[A-Za-z]{3}", text):  # at least one 3-letter word
                problems.append(f"{paper_id} {q_no}: no real text ({text!r})")
                continue

            is_or = bool(part.get("or"))
            if record_id in by_id and not is_or:
                # Same part transcribed twice (e.g. from two pages): keep the longer text.
                old = by_id[record_id]
                problems.append(f"{paper_id} {q_no}: transcribed twice, kept the longer text")
                if len(text) > len(old["text"]):
                    old["text"] = text
                continue
            option = 1
            while record_id in by_id:  # OR options share a q_no: make the id unique
                option += 1
                record_id = f"{paper_id}_{q_no}_opt{option}"

            record = {
                "id": record_id,
                **meta,
                "q_no": q_no,
                "marks": int(marks) if marks.is_integer() else marks,
                "marks_inferred": inferred,
                "is_or_option": is_or,
                "group_instruction": info["instruction"],
                "has_diagram": "[Diagram" in text,
                "text": text,
                "source_file": source_file,
                "page": page,
            }
            by_id[record_id] = record
            records.append(record)
    return records


# ---------------------------------------------------------------------------
# 4. Main: loop over papers, save, print a summary
# ---------------------------------------------------------------------------
def process_subject(subject, refresh=False):
    pdf_paths = sorted((RAW_DIR / subject).glob("*.pdf"))
    if not pdf_paths:
        sys.exit(f"No PDFs found in {RAW_DIR / subject}")

    all_records, problems = [], []
    print(f"Splitting {len(pdf_paths)} {subject.upper()} papers...\n")

    for pdf_path in pdf_paths:
        meta = parse_filename(pdf_path.name)
        if meta is None:
            problems.append(f"{pdf_path.name}: file name not recognised, skipped")
            continue
        paper_id = f"{meta['subject']}_{meta['year']}_{meta['session']}"
        print(f"  {paper_id}", flush=True)

        groups = ask_llm_for_paper(pdf_path, refresh=refresh)
        records = build_records(meta, paper_id, pdf_path.name, groups, problems)
        all_records += records

        numbers = sorted({int(r["q_no"][1]) for r in records})
        missing = [n for n in range(1, 7) if n not in numbers]
        note = f"   (missing Q{', Q'.join(map(str, missing))})" if missing else ""
        print(f"      -> {len(records)} sub-questions{note}")

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_file = PROCESSED_DIR / f"{subject}_split.json"
    out_file.write_text(json.dumps(all_records, indent=2, ensure_ascii=False))

    print(f"\nPapers processed : {len(pdf_paths)}")
    print(f"Records saved    : {len(all_records)}  ->  {out_file.relative_to(PROJECT_ROOT)}")
    print(f"Problems         : {len(problems)}")
    for problem in problems:
        print(f"   - {problem}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Split exam papers into sub-questions.")
    parser.add_argument("subject", help="folder name under data/raw, e.g. dbms")
    parser.add_argument("--refresh", action="store_true", help="re-ask the LLM, ignore cache")
    args = parser.parse_args()
    process_subject(args.subject, refresh=args.refresh)
