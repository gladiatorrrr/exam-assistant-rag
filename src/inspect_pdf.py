"""Print the text of every page in a PDF, to check if it is text-based or scanned."""
import sys

import pdfplumber


def main():
    if len(sys.argv) != 2:
        print("Usage: python src/inspect_pdf.py <path-to-pdf>")
        sys.exit(1)

    pdf_path = sys.argv[1]

    with pdfplumber.open(pdf_path) as pdf:
        print(f"File: {pdf_path}")
        print(f"Pages: {len(pdf.pages)}")

        for page_number, page in enumerate(pdf.pages, start=1):
            print(f"\n===== Page {page_number} =====")
            text = page.extract_text()
            if text and text.strip():
                print(text)
            else:
                print("[NO TEXT FOUND — probably scanned]")


if __name__ == "__main__":
    main()
