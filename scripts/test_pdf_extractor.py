import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT_DIR))

from backend.pdf_extractor import extract_pdf_text


def test_extraction():

    pdf_path = Path(
        input("Enter PDF file path: ").strip().strip('"')
    )

    if not pdf_path.is_file():
        print("ERROR: PDF file not found.")
        return

    try:
        result = extract_pdf_text(pdf_path.read_bytes())

        print("\nPDF TEXT EXTRACTION SUCCESSFUL")
        print("=" * 50)

        print("Total pages:", result["total_pages"])

        print(
            "Extracted pages:",
            len(result["extracted_pages"])
        )

        print("Missing pages:", result["missing_pages"])

        for page in result["extracted_pages"]:

            print(f"\nPage {page['page']}")
            print("-" * 50)
            print(page["text"][:500])

    except Exception as error:
        print("ERROR:", error)


if __name__ == "__main__":
    test_extraction()