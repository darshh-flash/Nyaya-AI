

from pathlib import Path
from threading import Lock
import re
from qdrant_client import QdrantClient, models

BASE_DIR = Path(__file__).resolve().parent.parent

DB_PATH = BASE_DIR / "data" / "vector_db"

MODEL_NAME = "BAAI/bge-small-en-v1.5"
COLLECTION_NAME = "nyaya_legal_documents"

DB_LOCK = Lock()
_CLIENT = None


def _client_locked():
    # Caller must hold DB_LOCK. With the lock all database operations
    # and shutdown are serialized across FastAPI's worker threads.
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = QdrantClient(
            path=str(DB_PATH),
            force_disable_check_same_thread=True
        )
    return _CLIENT


def close_retriever():
    global _CLIENT
    with DB_LOCK:
        if _CLIENT is not None:
            client, _CLIENT = _CLIENT, None
            client.close()


START_PAGES = {
    "karnataka_land_reforms_1961.pdf": 27,
    "karnataka_rent_1999.pdf": 7,
    "karnataka_shops_1961.pdf": 7
}


def retrieve_documents(question, limit=5):

    q = question.lower()

    selected_file = None
    section_search = False

    # Identify the requested Act
    if "rent act" in q:
        selected_file = "karnataka_rent_1999.pdf"

    elif "land reforms" in q:
        selected_file = "karnataka_land_reforms_1961.pdf"

    elif "shops and commercial" in q or "shops act" in q:
        selected_file = "karnataka_shops_1961.pdf"

    # For known sections, use the actual page locations in the indexed PDFs.
    # This avoids relying only on semantic similarity for exact provisions.
    page_range = None
    if selected_file == "karnataka_rent_1999.pdf" and (
        re.search(r"\bsection\s+27\b", q)
        or ("evict" in q and "ground" in q)
    ):
        page_range = (26, 31)
        limit = 18
    elif selected_file == "karnataka_shops_1961.pdf" and (
        re.search(r"\bsection\s+7\b", q)
        or ("hours" in q and any(term in q for term in
                                  ("daily", "weekly", "work")))
    ):
        page_range = (13, 13)
        limit = 8
    elif selected_file == "karnataka_land_reforms_1961.pdf" and (
        re.search(r"\bsection\s+24\b", q)
        or ("tenant" in q and any(term in q for term in
                                   ("heritable", "inherit", "heir")))
    ):
        page_range = (40, 40)
        limit = 8

    section_search = page_range is not None
    filters = []

    for filename, start_page in START_PAGES.items():

        if selected_file and filename != selected_file:
            continue

        conditions = [
            models.FieldCondition(
                key="filename",
                match=models.MatchValue(value=filename)
            ),
            models.FieldCondition(
                key="page",
                range=models.Range(gte=start_page)
            )
        ]

        if page_range is not None:
            conditions.append(
                models.FieldCondition(
                    key="page",
                    range=models.Range(gte=page_range[0], lte=page_range[1])
                )
            )

        filters.append(
            models.Filter(must=conditions)
        )

    legal_filter = models.Filter(should=filters)

    with DB_LOCK:
        client = _client_locked()
        results = client.query_points(
            collection_name=COLLECTION_NAME,
            query=models.Document(
                text=question,
                model=MODEL_NAME
            ),
            query_filter=legal_filter,
            limit=limit,
            with_payload=True
        ).points

        if section_search:
            results.sort(
                key=lambda result: (
                    result.payload["page"],
                    result.payload["chunk_number"]
                )
            )

        documents = []

        for result in results:

            documents.append({
                "document": result.payload["document"],
                "filename": result.payload["filename"],
                "page": result.payload["page"],
                "text": result.payload["text"],
                "score": float(result.score)
            })

        print("Retrieved PDF pages:",
              sorted({(doc["filename"], doc["page"]) for doc in documents}))
        return documents


