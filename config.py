"""Shared paths and model settings. Exported variables take precedence over .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)

DB_PATH = str(ROOT / "database" / "youtube_data.db")
CHROMA_PATH = str(ROOT / "chroma_db")
COOKIES_PATH = str(ROOT / "cookies.txt")
COLLECTION_NAME = "youtube_transcripts"

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
# Use the same model for indexing and querying. Rebuild the index if it changes.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")
LLM_MODEL = os.getenv("CHAT_MODEL", "qwen2.5-32b-local:latest")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

CHUNK_SIZE = 700  # words
CHUNK_OVERLAP = 100
EMBED_BATCH_SIZE = 32
TOP_K = 5
