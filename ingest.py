"""
ingest.py — RAG Ingestion Pipeline

SQLite (captions + videos)
   → clean text
   → overlapping word chunks
   → nomic-embed-text embeddings via Ollama (batched)
   → ChromaDB upsert (deterministic IDs, safe to re-run)

Does NOT modify the existing database schema.
"""

import re
import sqlite3
import time

import chromadb
from ollama import Client as OllamaClient

from config import (
    CHROMA_PATH,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    DB_PATH,
    EMBED_BATCH_SIZE,
    EMBEDDING_MODEL,
    OLLAMA_HOST,
)


# ─────────────────────────────────────────────────────────────
# 1. Load transcripts from SQLite
# ─────────────────────────────────────────────────────────────
def load_transcripts(db_path: str = DB_PATH) -> list:
    """
    JOIN captions.full_transcript with videos.title and channel_id.
    Returns: [{"video_id": str, "title": str, "channel_id": str, "transcript": str}, ...]
    """
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT
            c.video_id,
            v.title,
            v.channel_id,
            c.full_transcript
        FROM captions c
        JOIN videos v ON c.video_id = v.video_id
        WHERE c.full_transcript IS NOT NULL
          AND TRIM(c.full_transcript) != ''
    """)
    rows = cursor.fetchall()
    conn.close()

    return [
        {
            "video_id": vid,
            "title": title or "Untitled",
            "channel_id": channel_id or "",
            "transcript": transcript,
        }
        for vid, title, channel_id, transcript in rows
    ]


# ─────────────────────────────────────────────────────────────
# 2. Text cleaning
# ─────────────────────────────────────────────────────────────
def clean_text(text: str) -> str:
    """
    Light-touch cleaning — preserves meaningful content:
    - Collapse runs of spaces/tabs → single space
    - Collapse 3+ newlines → double newline
    - Strip leading/trailing whitespace
    """
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ─────────────────────────────────────────────────────────────
# 3. Chunking (word-level sliding window)
# ─────────────────────────────────────────────────────────────
def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list:
    """
    Split text into overlapping word-level chunks.
    stride = chunk_size - overlap  (always > 0)
    """
    words = text.split()
    if not words:
        return []

    chunks = []
    start = 0
    stride = max(1, chunk_size - overlap)
    while start < len(words):
        end = start + chunk_size
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += stride
    return chunks


# ─────────────────────────────────────────────────────────────
# 4. Batch embedding
# ─────────────────────────────────────────────────────────────
def embed_batch(texts: list, ollama_client: OllamaClient) -> list:
    """
    Embed a list of text strings in a single Ollama call.
    Returns list of embedding vectors (list of list of float).
    Uses ollama >= 0.3 API: response.embeddings
    """
    response = ollama_client.embed(model=EMBEDDING_MODEL, input=texts)
    return response.embeddings


# ─────────────────────────────────────────────────────────────
# 5. Main ingestion
# ─────────────────────────────────────────────────────────────
def run_ingestion():
    print("=" * 60)
    print("  RAG INGESTION PIPELINE")
    print("=" * 60)

    # Step 1 — verify Ollama
    print(f"\n[1/5] Connecting to Ollama ({OLLAMA_HOST})...")
    ollama = OllamaClient(host=OLLAMA_HOST)
    try:
        probe = ollama.embed(model=EMBEDDING_MODEL, input=["ping"])
        dim = len(probe.embeddings[0])
        print(f"  OK  model={EMBEDDING_MODEL}  dim={dim}")
    except Exception as exc:
        print(f"  ERR Cannot reach Ollama: {exc}")
        print("      Start it with:  ollama serve")
        raise SystemExit(1)

    # Step 2 — load SQLite
    print("\n[2/5] Loading transcripts from SQLite...")
    print(f"      {DB_PATH}")
    records = load_transcripts()
    print(f"  OK  {len(records)} videos with transcripts")
    if not records:
        print("  ERR No transcripts. Run the Streamlit app (app.py) to fetch channel data first.")
        raise SystemExit(1)

    # Step 3 — chunk
    print(f"\n[3/5] Cleaning and chunking (size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP})...")
    all_chunks = []
    for rec in records:
        cleaned = clean_text(rec["transcript"])
        for idx, chunk_content in enumerate(chunk_text(cleaned)):
            all_chunks.append(
                {
                    "id": f"{rec['video_id']}_chunk_{idx}",
                    "document": chunk_content,
                    "metadata": {
                        "video_id": rec["video_id"],
                        "channel_id": rec["channel_id"],
                        "title": rec["title"],
                        "chunk_id": idx,
                    },
                }
            )
    total_chunks = len(all_chunks)
    print(f"  OK  {total_chunks} chunks from {len(records)} videos")

    # Step 4 — ChromaDB
    print(f"\n[4/5] Opening ChromaDB at {CHROMA_PATH}...")
    chroma = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = chroma.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    print(f"  OK  collection='{COLLECTION_NAME}' | existing vectors={collection.count()}")

    # Step 5 — embed + upsert in batches
    print(f"\n[5/5] Embedding + upserting (batch={EMBED_BATCH_SIZE})...")
    total_embedded = 0
    t0 = time.time()

    for i in range(0, total_chunks, EMBED_BATCH_SIZE):
        batch = all_chunks[i : i + EMBED_BATCH_SIZE]
        texts = [b["document"] for b in batch]
        embeddings = embed_batch(texts, ollama)
        total_embedded += len(embeddings)

        collection.upsert(
            ids=[b["id"] for b in batch],
            documents=texts,
            embeddings=embeddings,
            metadatas=[b["metadata"] for b in batch],
        )

        elapsed = time.time() - t0
        pct = total_embedded / total_chunks * 100
        print(f"  Embedding {total_embedded}/{total_chunks} ({pct:.1f}%)  [{elapsed:.1f}s]")

    total_time = time.time() - t0
    final_count = collection.count()

    # Summary
    print("\n" + "=" * 60)
    print("  INGESTION COMPLETE")
    print("=" * 60)
    print(f"  Videos processed:      {len(records)}")
    print(f"  Transcripts processed: {len(records)}")
    print(f"  Chunks created:        {total_chunks}")
    print(f"  Embeddings generated:  {total_embedded}")
    print(f"  Vectors in ChromaDB:   {final_count}")
    print(f"  Embedding model:       {EMBEDDING_MODEL}")
    print(f"  Time elapsed:          {total_time:.1f}s")
    print("=" * 60)

    # Spot-check — verify channel_id is now present in metadata
    peek = collection.get(limit=1, include=["documents", "metadatas"])
    if peek["ids"]:
        sample_meta = peek["metadatas"][0]
        print(f"\n  Sample ID:         {peek['ids'][0]}")
        print(f"  Sample channel_id: {sample_meta.get('channel_id', '!! MISSING !!')}")
        print(f"  Sample title:      {sample_meta.get('title')}")
        print(f"  Sample metadata:   {sample_meta}")
        print(f"  Sample text:       {peek['documents'][0][:120]}...")

    return final_count


if __name__ == "__main__":
    run_ingestion()
