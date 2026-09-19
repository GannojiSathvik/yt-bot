"""
main.py — Interactive YouTube RAG CLI

Usage:
    python main.py

Type a question at the prompt and press Enter.
Type 'exit' or 'quit' (or Ctrl+C) to stop.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rag import ask
from config import EMBEDDING_MODEL, LLM_MODEL, TOP_K

BANNER = f"""
╔══════════════════════════════════════════════════════════════╗
║        YouTube Transcript RAG  —  Powered by Ollama          ║
║  Embeddings : {EMBEDDING_MODEL:<42} ║
║  Generation : {LLM_MODEL:<42} ║
║  Top-K      : {str(TOP_K):<42} ║
╚══════════════════════════════════════════════════════════════╝
Type your question and press Enter.
Commands: exit | quit
"""


def main():
    print(BANNER)

    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not question:
            continue

        if question.lower() in {"exit", "quit", "q", "bye"}:
            print("Goodbye!")
            break

        print("\nSearching transcripts...\n")

        try:
            result = ask(question)
        except Exception as exc:
            print(f"[Error] {exc}\n")
            continue

        # Answer
        print("A:")
        print(result["answer"])

        # Sources
        if result["sources"]:
            print("\nSources:")
            for i, src in enumerate(result["sources"], 1):
                print(f"  {i}. {src['title']}")
        else:
            print("\n(No sources retrieved.)")

        print("\n" + "─" * 62 + "\n")


if __name__ == "__main__":
    main()
