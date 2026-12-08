
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import QdrantClient, models

BASE_DIR = Path(__file__).resolve().parent.parent

DATASET_PATH = BASE_DIR / "data" / "processed" / "legal_chunks.json"
DB_PATH = BASE_DIR / "data" / "vector_db"

MODEL_NAME = "BAAI/bge-small-en-v1.5"
COLLECTION_NAME = "nyaya_legal_documents"


def build_vector_database():

    print("NYAYA AI - VECTOR DATABASE")
    print("=" * 50)

    with open(DATASET_PATH, "r", encoding="utf-8") as file:
        chunks = json.load(file)

    print(f"Loaded {len(chunks)} legal chunks")

    client = QdrantClient(path=str(DB_PATH))

    try:
        if not client.collection_exists(COLLECTION_NAME):
            client.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=models.VectorParams(
                    size=client.get_embedding_size(MODEL_NAME),
                    distance=models.Distance.COSINE
                )
            )

        print("Generating embeddings...")

        client.upload_collection(
            collection_name=COLLECTION_NAME,
            vectors=[
                models.Document(
                    text=chunk["text"],
                    model=MODEL_NAME
                )
                for chunk in chunks
            ],
            payload=chunks,
            ids=[
                str(uuid5(NAMESPACE_URL, chunk["id"]))
                for chunk in chunks
            ],
            batch_size=32,
            wait=True
        )

        count = client.count(
            collection_name=COLLECTION_NAME,
            exact=True
        ).count

        print("=" * 50)
        print("VECTOR DATABASE CREATED SUCCESSFULLY")
        print(f"Total stored vectors: {count}")

        question = "What are the rights of tenants?"

        results = client.query_points(
            collection_name=COLLECTION_NAME,
            query=models.Document(
                text=question,
                model=MODEL_NAME
            ),
            limit=3,
            with_payload=True
        ).points

        print("\nTEST SEARCH RESULTS")
        print("=" * 50)

        for result in results:
            payload = result.payload

            print(f"\nDocument: {payload['document']}")
            print(f"Page: {payload['page']}")
            print(f"Similarity score: {result.score:.4f}")
            print(f"Text: {payload['text'][:500]}")

    finally:
        client.close()


if __name__ == "__main__":
    build_vector_database()
