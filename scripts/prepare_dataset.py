
import json
import re
from pathlib import Path
from pypdf import PdfReader


# Project directories

BASE_DIR = Path(__file__).resolve().parent.parent

RAW_DIR = BASE_DIR / "data" / "raw"

PROCESSED_DIR = BASE_DIR / "data" / "processed"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = PROCESSED_DIR / "legal_chunks.json"


# Legal document information

DOCUMENTS = {
    "karnataka_land_reforms_1961.pdf": {
        "title": "Karnataka Land Reforms Act, 1961",
        "source": None
    },

    "karnataka_rent_1999.pdf": {
        "title": "Karnataka Rent Act, 1999",
        "source": None
    },

    "karnataka_shops_1961.pdf": {
        "title": "Karnataka Shops and Commercial Establishments Act, 1961",
        "source": None
    }
}


# Clean extracted text

def clean_text(text):

    text = text.replace("\x00", "")

    text = re.sub(r"\s+", " ", text)

    return text.strip()


# Split text into overlapping chunks

def split_into_chunks(
    text,
    chunk_size=180,
    overlap=40
):

    if not 0 <= overlap < chunk_size:
        raise ValueError("Invalid overlap size")

    words = text.split()

    chunks = []

    start = 0

    while start < len(words):

        end = min(start + chunk_size, len(words))

        chunk = " ".join(words[start:end])

        if chunk.strip():
            chunks.append(chunk)

        if end == len(words):
            break

        start = end - overlap

    return chunks


# Extract PDF text and create chunks

def process_pdf(pdf_path):

    document_info = DOCUMENTS[pdf_path.name]

    print(f"\nProcessing: {pdf_path.name}")

    reader = PdfReader(str(pdf_path))

    document_chunks = []

    empty_pages = 0

    print(f"Total PDF pages: {len(reader.pages)}")

    for page_number, page in enumerate(
        reader.pages,
        start=1
    ):

        try:
            text = page.extract_text() or ""

        except Exception as error:
            print(f"Page {page_number}: {error}")
            empty_pages += 1
            continue

        text = clean_text(text)

        if not text:

            empty_pages += 1

            print(
                f"Warning: No text on page {page_number}"
            )

            continue

        chunks = split_into_chunks(text)

        for chunk_number, chunk in enumerate(
            chunks,
            start=1
        ):

            chunk_data = {

                "id": (
                    f"{pdf_path.stem}_"
                    f"{page_number}_"
                    f"{chunk_number}"
                ),

                "document": document_info["title"],

                "filename": pdf_path.name,

                "page": page_number,

                "chunk_number": chunk_number,

                "text": chunk,

                "source": document_info["source"]

            }

            document_chunks.append(chunk_data)

    print(f"Chunks generated: {len(document_chunks)}")

    print(f"Pages without text: {empty_pages}")

    return document_chunks


# Main dataset preparation function

def prepare_dataset():

    all_chunks = []

    processed_documents = 0

    failed_documents = []

    print("=" * 50)

    print("NYAYA AI - LEGAL DATASET PREPARATION")

    print("=" * 50)

    for filename in DOCUMENTS:

        pdf_path = RAW_DIR / filename

        if not pdf_path.exists():

            print(f"\nMissing file: {filename}")

            failed_documents.append(filename)

            continue

        try:

            chunks = process_pdf(pdf_path)

            if not chunks:

                failed_documents.append(filename)

                continue

            all_chunks.extend(chunks)

            processed_documents += 1

        except Exception as error:

            print(f"Error processing {filename}: {error}")

            failed_documents.append(filename)

    if not all_chunks:

        raise RuntimeError(
            "No legal text extracted. Check your PDFs."
        )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            all_chunks,
            file,
            ensure_ascii=False,
            indent=4
        )

    print("\n" + "=" * 50)

    print("DATASET PREPARATION FINISHED")

    print("=" * 50)

    print(f"Documents processed: {processed_documents}")

    print(f"Total legal chunks: {len(all_chunks)}")

    print(f"Saved to: {OUTPUT_FILE}")

    if failed_documents:

        print("\nMissing or failed documents:")

        for filename in failed_documents:
            print(f"- {filename}")

        print("\nDataset is incomplete.")

    else:

        print("\nAll seven documents were processed.")


if __name__ == "__main__":

    prepare_dataset()
