"""
rag.py — RAG Answer Generation

Retrieves top-K transcript chunks from ChromaDB, assembles a strict
context prompt, and calls the configured chat model via Ollama to generate a
grounded, source-attributed answer.
"""

from ollama import Client as OllamaClient

from config import LLM_MODEL, OLLAMA_HOST, TOP_K
from retriever import retrieve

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


def _build_context(chunks: list) -> tuple[str, list]:
    """Number each video once, in the same order as the displayed citations."""
    numbers = {}
    sources = []
    parts = []
    for chunk in chunks:
        video_id = chunk["video_id"]
        if video_id not in numbers:
            sources.append({"title": chunk["title"], "video_id": video_id})
            numbers[video_id] = len(sources)
        parts.append(f'[Source {numbers[video_id]}: "{chunk["title"]}"]\n{chunk["text"]}')
    return "\n\n---\n\n".join(parts), sources


def ask(question: str, top_k: int = TOP_K) -> dict:
    """
    Full RAG pipeline:
      1. Retrieve top-K chunks via the configured embedding model and ChromaDB
      2. Build context string
      3. Send context + question to the configured chat model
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
            "answer": "I couldn't find that information in the available transcripts.",
            "sources": [],
            "chunks": [],
        }

    # ── Prompt ────────────────────────────────────────────────
    context, sources = _build_context(chunks)
    prompt = RAG_PROMPT.format(context=context, question=question)

    # ── Generate ──────────────────────────────────────────────
    ollama = OllamaClient(host=OLLAMA_HOST)
    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    answer = response.message.content.strip()

    return {
        "answer": answer,
        "sources": sources,
        "chunks": chunks,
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
