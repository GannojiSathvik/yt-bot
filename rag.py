"""
rag.py — RAG Answer Generation

Retrieves top-K transcript chunks from ChromaDB, assembles a strict
context prompt, and calls mistral-small3.1 via Ollama to generate a
grounded, source-attributed answer.
"""

from ollama import Client as OllamaClient
from retriever import retrieve
from config import OLLAMA_HOST, LLM_MODEL, TOP_K


# ── Strict RAG prompt ─────────────────────────────────────────
# Model is instructed to use ONLY supplied context and to admit
# when the answer is not present rather than inventing facts.
RAG_PROMPT = """\
You are a YouTube transcript question-answering assistant.

Answer the user's question using ONLY the supplied transcript context below.
Do not use outside knowledge when answering.
Do not invent facts.

If the answer cannot be found in the supplied context, say exactly:
"I couldn't find that information in the available transcripts."

When possible, mention which video the information came from.

TRANSCRIPT CONTEXT:
{context}

USER QUESTION:
{question}

ANSWER:"""


def _build_context(chunks: list) -> str:
    """Format retrieved chunks into a labelled context block."""
    parts = [
        f'[Source {i}: "{chunk["title"]}"]\n{chunk["text"]}'
        for i, chunk in enumerate(chunks, 1)
    ]
    return "\n\n---\n\n".join(parts)


def _dedup_sources(chunks: list) -> list:
    """Return ordered, deduplicated list of source dicts."""
    seen = set()
    sources = []
    for chunk in chunks:
        key = chunk["video_id"]
        if key not in seen:
            seen.add(key)
            sources.append({"title": chunk["title"], "video_id": chunk["video_id"]})
    return sources


def ask(question: str, top_k: int = TOP_K) -> dict:
    """
    Full RAG pipeline:
      1. Retrieve top-K chunks via nomic-embed-text + ChromaDB
      2. Build context string
      3. Send context + question to mistral-small3.1
      4. Return structured result

    Returns:
        {
            "answer":  str,
            "sources": [{"title": str, "video_id": str}, ...],
            "chunks":  list   # raw retrieved chunks (for debugging)
        }
    """
    # ── Retrieve ──────────────────────────────────────────────
    chunks = retrieve(question, top_k=top_k)
    if not chunks:
        return {
            "answer":  "I couldn't find that information in the available transcripts.",
            "sources": [],
            "chunks":  [],
        }

    # ── Prompt ────────────────────────────────────────────────
    context = _build_context(chunks)
    prompt  = RAG_PROMPT.format(context=context, question=question)

    # ── Generate ──────────────────────────────────────────────
    ollama = OllamaClient(host=OLLAMA_HOST)
    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    answer = response.message.content.strip()

    return {
        "answer":  answer,
        "sources": _dedup_sources(chunks),
        "chunks":  chunks,
    }


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "What topics are covered in these videos?"
    print(f"\nQuestion: {q}\n")
    result = ask(q)
    print("Answer:")
    print(result["answer"])
    print("\nSources:")
    for i, s in enumerate(result["sources"], 1):
        print(f"  {i}. {s['title']}")
