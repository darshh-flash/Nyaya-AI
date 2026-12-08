import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT_DIR))

from backend.document_analyzer import analyze_document


pdf_path = Path(
    input("Enter PDF file path: ").strip().strip('"')
)

if not pdf_path.is_file():
    print("ERROR: PDF file not found.")
    sys.exit(1)

print("\n1. Summarize document")
print("2. Identify important clauses")
print("3. Ask a document question")

choice = input("\nSelect an option: ").strip()

operations = {
    "1": "summary",
    "2": "clauses",
    "3": "question"
}

if choice not in operations:
    print("Invalid option.")
    sys.exit(1)

operation = operations[choice]

question = ""

if operation == "question":
    question = input("Enter your question: ")

try:
    result = analyze_document(
        pdf_path.read_bytes(),
        operation=operation,
        question=question
    )

    print("\nDOCUMENT ANALYSIS")
    print("=" * 50)

    print(result["answer"])

    print("\nSources:", result["sources"])

    print("Total pages:", result["total_pages"])

except Exception as error:
    print("ERROR:", error)