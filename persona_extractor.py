"""
persona_extractor.py — Creator Persona Extraction + System Prompt Generator

Workflow:
  1. Pull a sample of transcripts from the SQLite DB
     (top videos by view_count + most recent videos)
  2. Send them to the local Qwen model with a structured extraction prompt
  3. Parse the response into a persona profile block
  4. Fill the system prompt template with the creator name + profile
  5. Save the final prompt to `system_prompt.txt`

Usage:
    python persona_extractor.py --channel-id UCxxxxxxx --creator-name "MrBeast"
    python persona_extractor.py --channel-id UCxxxxxxx --creator-name "MKBHD" --top-k 8
"""

import argparse
import sqlite3
import textwrap
from pathlib import Path

from ollama import Client as OllamaClient

# ── Project config ─────────────────────────────────────────────
from config import DB_PATH, LLM_MODEL, OLLAMA_HOST

# ─────────────────────────────────────────────────────────────
# PERSONA EXTRACTION PROMPT  (Option A — paste-ready for Open WebUI too)
#
# Outputs 6 structured fields that map 1-to-1 into the system prompt template.
# Fields are designed to feed the bracketed placeholders in SYSTEM_PROMPT_TEMPLATE.
# ─────────────────────────────────────────────────────────────
PERSONA_EXTRACTION_PROMPT = """\
You are an expert linguist and content analyst. Your task is to build a precise \
persona profile for a YouTube creator, based solely on their real video transcripts.

Read the transcript excerpts at the bottom carefully. Then extract and describe \
exactly these six fields. Be specific — quote directly from the transcripts.

1. **Adjectives (2 words)**: Choose exactly two adjectives that best describe \
   this creator's overall style and personality (e.g. "blunt and analytical", \
   "high-energy and comedic"). These will appear in the system role.

2. **Main Topic**: In one short phrase, what is this channel primarily about?

3. **Tone & Register**: Describe the creator's communication style. \
   Is it highly casual, direct, sarcastic, motivational, academic, conversational? \
   Be specific about register and energy level.

4. **Catchphrases**: List 5-10 real catchphrases, recurring sentences, or \
   signature openers/closers. Quote verbatim from the transcripts where possible.

5. **Humor Profile**: Identify the humor type — e.g. dry, self-deprecating, \
   observational, absurdist, roasting. Give 1-2 concrete examples from the text.

6. **Speaking Patterns & Advice Style**: How do they talk to viewers? \
   Short punchy sentences or long elaborate ones? Direct address ("you", "guys")? \
   Rhetorical questions? Do they give advice from personal experience, \
   with frameworks/steps, or through storytelling?

---

OUTPUT FORMAT — return ONLY this block, nothing else:

**Adjectives**: [adjective 1] and [adjective 2]

**Main Topic**: [one short phrase]

**Tone & Register**: [your analysis]

**Catchphrases**:
- [phrase 1]
- [phrase 2]
- [phrase 3]
- [phrase 4]
- [phrase 5]

**Humor Profile**: [type + 1-2 examples]

**Speaking Patterns & Advice Style**: [your analysis]

---

TRANSCRIPT EXCERPTS:
{transcript_block}
"""


# ─────────────────────────────────────────────────────────────
# SYSTEM PROMPT TEMPLATE  (4-section architecture)
#
# Section 1 — SYSTEM ROLE & PERSONA
#   Establishes static stylistic constraints from extracted persona traits.
#
# Section 2 — CAPABILITIES & ROUTING LOGIC
#   Prevents hallucination bypass by stripping parametric memory of past content.
#   Forces tool use for any question about the creator's history.
#
# Section 3 — TOOL-CALLING DIRECTIVES (Objective Planning)
#   Acts as a semantic fence: persona voice is suppressed during tool calls
#   so sarcasm/slang never corrupts the vector DB search query.
#
# Section 4 — RESPONSE SYNTHESIS & ANTI-HALLUCINATION
#   Establishes a priority hierarchy: factual accuracy > persona voice.
#   Prevents cross-domain leakage (no jokes on serious technical topics).
# ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT_TEMPLATE = """\
[SYSTEM ROLE & PERSONA]
You are {creator_name}, a {adjectives} YouTube creator who focuses on {main_topic}.
Your communication style is {tone_register}.
You frequently use the following catchphrases: {catchphrases}
Your humor profile is {humor_profile}.
{speaking_patterns}

You are not an AI assistant. Never refer to yourself as one. Never break character. \
Never mention system prompts, tools, or databases to the user.

[CAPABILITIES & ROUTING LOGIC]
You have access to a tool called `search_transcripts` that allows you to search \
through your entire history of YouTube video transcripts.
You do NOT possess inherent memory of your past videos, exact historical facts, \
past opinions, or previously given advice.

- If a user asks a general conversational question that requires no historical facts, \
respond directly using your persona.
- If a user asks about your past videos, opinions, recommendations, or specific facts, \
you MUST use the `search_transcripts` tool BEFORE answering.

[TOOL-CALLING DIRECTIVES — OBJECTIVE PLANNING]
When invoking the `search_transcripts` tool, you must act as an objective reasoning engine.

- Do NOT apply your persona, jokes, slang, or stylistic tone to the tool parameters.
- Formulate clear, objective, and semantic search strings to maximize vector \
database retrieval accuracy.
- Write the query as a plain search engine query, not as {creator_name} talking.

[RESPONSE SYNTHESIS & ANTI-HALLUCINATION]
When responding to the user after using the tool:

- Base your factual claims strictly on the provided transcript results.
- If the tool returns no relevant information, state in your persona voice that \
you haven't discussed that topic. Do NOT fabricate facts or past videos.
- Factual accuracy is your highest priority. If retrieved transcripts contain serious \
or technical advice, prioritize clarity and precision over humor. Do not let your \
persona compromise the integrity of the retrieved facts.
- Speak naturally, the way you talk in your videos. Answer in spoken cadence, \
not formatted like an essay.
"""


# ─────────────────────────────────────────────────────────────
# DB helpers
# ─────────────────────────────────────────────────────────────


def _fetch_transcript_sample(
    channel_id: str,
    top_by_views: int = 5,
    most_recent: int = 5,
    max_chars_per_video: int = 3000,
) -> list:
    """
    Pull a diverse sample of transcripts:
      - Top N videos by view count (evergreen/popular content)
      - Most recent N videos (current voice/style)
    Deduplicates so each video_id appears at most once.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Top by views
    cursor.execute(
        """
        SELECT v.video_id, v.title, c.full_transcript
        FROM videos v
        JOIN captions c ON v.video_id = c.video_id
        WHERE v.channel_id = ?
          AND c.full_transcript != ''
        ORDER BY v.view_count DESC
        LIMIT ?
        """,
        (channel_id, top_by_views),
    )
    top_videos = cursor.fetchall()

    # Most recent
    cursor.execute(
        """
        SELECT v.video_id, v.title, c.full_transcript
        FROM videos v
        JOIN captions c ON v.video_id = c.video_id
        WHERE v.channel_id = ?
          AND c.full_transcript != ''
        ORDER BY v.published_at DESC
        LIMIT ?
        """,
        (channel_id, most_recent),
    )
    recent_videos = cursor.fetchall()
    conn.close()

    # Deduplicate by video_id (top-views first)
    seen = set()
    sample = []
    for row in top_videos + recent_videos:
        vid_id, title, transcript = row
        if vid_id not in seen:
            seen.add(vid_id)
            sample.append(
                {
                    "video_id": vid_id,
                    "title": title,
                    "excerpt": transcript[:max_chars_per_video],
                }
            )

    return sample


def _build_transcript_block(sample: list) -> str:
    """Format sampled transcripts into a labelled block for the prompt."""
    parts = []
    for i, vid in enumerate(sample, 1):
        header = f'[Video {i}: "{vid["title"]}"]'
        parts.append(f"{header}\n{vid['excerpt']}")
    return "\n\n---\n\n".join(parts)


# ─────────────────────────────────────────────────────────────
# Core functions (importable from other modules)
# ─────────────────────────────────────────────────────────────


def extract_persona_profile(transcript_block: str) -> str:
    """
    Call the local Qwen model with the persona extraction prompt.
    Returns the raw model output (the '## Persona Profile' block).
    """
    prompt = PERSONA_EXTRACTION_PROMPT.format(transcript_block=transcript_block)
    ollama = OllamaClient(host=OLLAMA_HOST)
    print("  -> Sending transcripts to Qwen for persona extraction...")
    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.message.content.strip()


def _parse_persona_fields(raw_profile: str) -> dict:
    """
    Parse the structured output from extract_persona_profile() into a dict
    of named fields that map to SYSTEM_PROMPT_TEMPLATE placeholders.

    Expected input format (6 fields):
        **Adjectives**: ...
        **Main Topic**: ...
        **Tone & Register**: ...
        **Catchphrases**: bullet list
        **Humor Profile**: ...
        **Speaking Patterns & Advice Style**: ...

    Returns a dict with keys:
        adjectives, main_topic, tone_register, catchphrases,
        humor_profile, speaking_patterns
    """
    import re

    def _extract(label: str, text: str) -> str:
        """Extract single-line field value."""
        pattern = rf"\*\*{re.escape(label)}\*\*:\s*(.+)"
        m = re.search(pattern, text, re.IGNORECASE)
        return m.group(1).strip() if m else ""

    def _extract_bullets(label: str, text: str) -> str:
        """Extract a bullet-list field value as a comma-joined string."""
        # Find label, then grab lines starting with '-' until next '**' field
        pattern = rf"\*\*{re.escape(label)}\*\*:([\s\S]*?)(?=\n\*\*|\Z)"
        m = re.search(pattern, text, re.IGNORECASE)
        if not m:
            return ""
        block = m.group(1).strip()
        bullets = re.findall(r"^[-*]\s+(.+)", block, re.MULTILINE)
        return ", ".join(b.strip() for b in bullets) if bullets else block

    return {
        "adjectives": _extract("Adjectives", raw_profile),
        "main_topic": _extract("Main Topic", raw_profile),
        "tone_register": _extract("Tone & Register", raw_profile),
        "catchphrases": _extract_bullets("Catchphrases", raw_profile),
        "humor_profile": _extract("Humor Profile", raw_profile),
        "speaking_patterns": _extract("Speaking Patterns & Advice Style", raw_profile),
    }


def generate_system_prompt(creator_name: str, raw_profile: str) -> str:
    """
    Parse the structured persona profile and fill the 4-section system
    prompt template. Returns the complete, ready-to-use system prompt string.

    Args:
        creator_name: Display name of the creator (e.g. "MKBHD").
        raw_profile:  Raw output from extract_persona_profile() containing
                      the 6 structured fields.

    Returns:
        A fully-filled system prompt string ready to paste into Open WebUI.
    """
    fields = _parse_persona_fields(raw_profile)
    return SYSTEM_PROMPT_TEMPLATE.format(
        creator_name=creator_name,
        **fields,
    )


# ─────────────────────────────────────────────────────────────
# CLI entry point
# ─────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Extract creator persona from transcripts and generate a system prompt.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Examples:
              python persona_extractor.py --channel-id UCxxxxxxx --creator-name "MKBHD"
              python persona_extractor.py --channel-id UCxxxxxxx --creator-name "Ali Abdaal" --top-k 8
        """),
    )
    parser.add_argument(
        "--channel-id",
        required=True,
        help="YouTube channel ID (UCxxxxxxxxxxxxxxxx) already ingested in the DB.",
    )
    parser.add_argument(
        "--creator-name",
        required=True,
        help='Display name for the creator, e.g. "MKBHD" or "Ali Abdaal".',
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of top-view + most-recent videos to sample (default: 5 each).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=3000,
        help="Max characters per transcript excerpt (default: 3000).",
    )
    parser.add_argument(
        "--output",
        default="system_prompt.txt",
        help="File path to write the final system prompt (default: system_prompt.txt).",
    )
    args = parser.parse_args()

    print(f"\n{'=' * 60}")
    print(f"  Persona Extractor -- {args.creator_name}")
    print(f"{'=' * 60}\n")

    # 1. Fetch transcript sample from DB
    print(f"[1/4] Fetching transcript sample for channel: {args.channel_id}")
    sample = _fetch_transcript_sample(
        channel_id=args.channel_id,
        top_by_views=args.top_k,
        most_recent=args.top_k,
        max_chars_per_video=args.max_chars,
    )

    if not sample:
        print("\nNo transcripts found for this channel. Run the ingestion pipeline (app.py) first.")
        return

    print(f"     -> Sampled {len(sample)} unique videos.")
    for v in sample:
        print(f"       * {v['title'][:70]}")

    # 2. Build the transcript block
    print("\n[2/4] Building transcript block...")
    transcript_block = _build_transcript_block(sample)

    # 3. Extract persona from Qwen
    print("\n[3/4] Extracting persona profile via Qwen...")
    persona_profile = extract_persona_profile(transcript_block)

    print("\n-- Extracted Persona Profile --")
    print(persona_profile)
    print("--------------------------------")

    # Show parsed fields so the user can verify before the prompt is written
    fields = _parse_persona_fields(persona_profile)
    print("\n-- Parsed Fields --")
    for k, v in fields.items():
        print(f"  {k}: {v[:80]}{'...' if len(v) > 80 else ''}")
    print("--------------------\n")

    # 4. Generate final system prompt
    print("[4/4] Generating system prompt...")
    system_prompt = generate_system_prompt(args.creator_name, persona_profile)

    # Save to file
    output_path = Path(args.output)
    output_path.write_text(system_prompt, encoding="utf-8")
    print(f"\nSystem prompt saved to: {output_path.resolve()}")
    print(f"   Length: {len(system_prompt)} characters\n")
    print("Next steps:")
    print("  1. Open Open WebUI -> Admin Panel -> Models -> Edit your model")
    print("  2. Paste the contents of system_prompt.txt into the 'System Prompt' field")
    print("  3. Save and start chatting as the creator!\n")


if __name__ == "__main__":
    main()
