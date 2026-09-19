"""
config.py — Central configuration for the YouTube Creator Persona RAG system.

All model names, paths, and tuning parameters live here.
Import this module from any service so that switching models or paths
requires editing only this file.
"""

import os

# ── Paths ─────────────────────────────────────────────────────────────────────
_ROOT = os.path.dirname(os.path.abspath(__file__))

DB_PATH         = os.path.join(_ROOT, "database", "youtube_data.db")
CHROMA_PATH     = os.path.join(_ROOT, "chroma_db")

# ── ChromaDB ───────────────────────────────────────────────────────────────────
COLLECTION_NAME = "youtube_transcripts"

# ── Ollama ────────────────────────────────────────────────────────────────────
OLLAMA_HOST     = os.environ.get("OLLAMA_HOST", "http://localhost:11434")

# Embedding model — used for BOTH document indexing and query embedding.
# MUST be the same model for both; do not change one without changing the other.
EMBEDDING_MODEL = "nomic-embed-text:latest"

# Generation model — used to produce the final RAG answer and persona profiles.
LLM_MODEL       = os.environ.get("CHAT_MODEL", "qwen2.5-32b-local:latest")

# ── YouTube API ────────────────────────────────────────────────────────────────
# Set via environment variable to keep the key out of source control.
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "")

# Optional: path to a Mozilla-format cookies.txt file for transcript fetching.
COOKIES_PATH    = os.path.join(_ROOT, "cookies.txt")

# ── Chunking ───────────────────────────────────────────────────────────────────
CHUNK_SIZE       = 700    # approximate words per chunk
CHUNK_OVERLAP    = 100    # word overlap between consecutive chunks
EMBED_BATCH_SIZE = 32     # chunks per embedding batch

# ── Retrieval ──────────────────────────────────────────────────────────────────
TOP_K            = 5      # number of chunks to retrieve per query
