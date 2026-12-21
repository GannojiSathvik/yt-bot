"""
retriever.py — ChromaDB Semantic Retriever

Embeds a natural-language query using nomic-embed-text (same model used
at index time) and returns the top-K most relevant transcript chunks.
"""

import chromadb
from ollama import Client as OllamaClient

from config import (
    CHROMA_PATH,
    COLLECTION_NAME,
    EMBEDDING_MODEL,
    OLLAMA_HOST,
    TOP_K,
)


def get_collection():
    """Open the persisted ChromaDB collection (read-only after ingest)."""
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    return client.get_collection(name=COLLECTION_NAME)


def retrieve(question: str, top_k: int = TOP_K) -> list:
    """
    Embed the question and query ChromaDB for the closest chunks.

    Returns a list of dicts:
        {
            "text":     str,    # transcript chunk
            "video_id": str,
            "title":    str,
            "chunk_id": int,
            "distance": float,  # cosine distance — lower = more similar
        }
    """
    # Embed the query (MUST use same model as ingest)
    ollama = OllamaClient(host=OLLAMA_HOST)
    resp = ollama.embed(model=EMBEDDING_MODEL, input=[question])
    query_vec = resp.embeddings[0]

    # Query ChromaDB
    collection = get_collection()
    results = collection.query(
        query_embeddings=[query_vec],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    chunks = []
    for doc, meta, dist in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        chunks.append(
            {
                "text": doc,
                "video_id": meta.get("video_id", ""),
                "title": meta.get("title", "Unknown"),
                "chunk_id": meta.get("chunk_id", 0),
                "distance": dist,
            }
        )

    return chunks


if __name__ == "__main__":
    # Standalone retrieval test
    test_query = "What is discussed in these videos?"
    print(f"Query: {test_query}\n")
    results = retrieve(test_query)
    for i, r in enumerate(results, 1):
        print(f'[{i}] "{r["title"]}"  chunk={r["chunk_id"]}  dist={r["distance"]:.4f}')
        print(f"     {r['text'][:220]}...")
        print()
