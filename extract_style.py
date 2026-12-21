"""Small, resumable Claude annotation pilot over existing SQLite transcripts.

Defaults to an offline plan. --execute sends selected passages to Anthropic.
The source database is always opened read-only; no Ollama service is needed.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import requests

from annotation_schema import SCHEMA_VERSION, Annotation, validate_evidence
from config import DB_PATH, ROOT
from storage import channel_coverage, connect_source

PROMPT_PATH = ROOT / "prompts" / "annotate_passage.txt"
PIPELINE_VERSION = "1.0"


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_records(path, channel_id):
    connection = connect_source(path)
    try:
        rows = connection.execute(
            """
            SELECT v.video_id, v.channel_id, v.title, v.published_at,
                   COALESCE(v.view_count, 0), c.full_transcript
            FROM videos v JOIN captions c ON c.video_id = v.video_id
            WHERE v.channel_id = ? AND TRIM(COALESCE(c.full_transcript, '')) != ''
            ORDER BY v.published_at DESC, v.video_id
        """,
            (channel_id,),
        ).fetchall()
    finally:
        connection.close()
    keys = ("video_id", "channel_id", "title", "published_at", "view_count", "text")
    return [dict(zip(keys, row)) for row in rows if row[-1].strip()]


def select_sample(records, count, holdout_count):
    """Alternate recent and popular videos; reserve whole videos deterministically."""
    if count <= holdout_count or holdout_count < 1:
        raise ValueError("--videos must exceed --holdout, which must be at least one")
    if len(records) < count:
        raise ValueError(
            f"Requested {count} videos, but only {len(records)} usable transcripts exist"
        )
    popular = sorted(records, key=lambda r: (-r["view_count"], r["video_id"]))
    selected = {}
    for recent, viewed in zip(records, popular):
        for record in (recent, viewed):
            if len(selected) < count:
                selected.setdefault(record["video_id"], record)
    ranked = sorted(selected.values(), key=lambda r: fingerprint(r["video_id"]))
    holdout = ranked[:holdout_count]
    training = ranked[holdout_count:]
    return training, holdout


def make_passages(record, words=450):
    """Non-overlapping target spans with context; retain exact character offsets.

    Prefer a punctuation boundary near the target length when one exists. Captions
    without punctuation fall back to word boundaries; context is never annotated.
    """
    if words < 50:
        raise ValueError("Passage size must be at least 50 words")
    text = record["text"]
    spans = list(re.finditer(r"\S+", text))
    passages = []
    first = 0
    while first < len(spans):
        last = min(first + words, len(spans))
        if last < len(spans):
            for candidate in range(last, max(first + words // 2, last - 60), -1):
                if re.search(r'[.!?]["\u201d\u2019\x27)]*$', spans[candidate - 1].group()):
                    last = candidate
                    break
        start = spans[first].start()
        end = spans[last].start() if last < len(spans) else len(text)
        passages.append(
            {
                "passage_id": f"{record['video_id']}_{len(passages):04d}",
                "video_id": record["video_id"],
                "channel_id": record["channel_id"],
                "title": record["title"],
                "published_at": record["published_at"],
                "start_char": start,
                "end_char": end,
                "target": text[start:end],
                "before": text[max(0, start - 500) : start],
                "after": text[end : end + 500],
                "target_is_start": first == 0,
                "target_is_end": last == len(spans),
                "transcript_hash": fingerprint(text),
            }
        )
        first = last
    return passages


def schedule_passages(records, words):
    """Round-robin beginning/middle/end first, so a short run spans videos."""
    queues = []
    for record in records:
        chunks = make_passages(record, words)
        order = list(
            dict.fromkeys([0, len(chunks) // 2, len(chunks) - 1] + list(range(len(chunks))))
        )
        queues.append([chunks[i] for i in order])
    return [
        queue[i]
        for i in range(max(map(len, queues), default=0))
        for queue in queues
        if i < len(queue)
    ]


def corpus_statistics(records):
    """Descriptive counts only; no claim that an n-gram is distinctive or a catchphrase."""
    per_video = []
    phrase_videos = Counter()
    for record in records:
        tokens = re.findall(r"\b[\w']+\b", record["text"].lower())
        counts = Counter(tokens)
        phrases = {" ".join(tokens[i : i + 3]) for i in range(max(0, len(tokens) - 2))}
        phrase_videos.update(phrases)
        per_video.append(
            {
                "video_id": record["video_id"],
                "words": len(tokens),
                "pronoun_counts": {word: counts[word] for word in ("i", "we", "you", "they")},
            }
        )
    return {
        "scope": "Extraction split only; English-oriented token counts; no punctuation/prosody inference",
        "videos": per_video,
        "repeated_phrase_candidates": [
            {"phrase": phrase, "distinct_videos": count}
            for phrase, count in sorted(
                phrase_videos.items(), key=lambda item: (-item[1], item[0])
            )[:50]
            if count >= 2
        ],
        "limitations": [
            "No reference corpus: frequency does not establish distinctiveness",
            "Counts include all speakers and sponsors; attribution requires review",
        ],
    }


def call_claude(api_key, model, rubric, passage, max_tokens):
    # Do not retry uncertain paid requests automatically. Saved successes resume later.
    response = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": max_tokens,
            "system": rubric,
            "messages": [{"role": "user", "content": json.dumps(passage, ensure_ascii=False)}],
            "output_config": {
                "format": {"type": "json_schema", "schema": Annotation.model_json_schema()}
            },
        },
        timeout=(15, 180),
    )
    if not response.ok:
        raise RuntimeError(
            f"Anthropic HTTP {response.status_code}; request ID: {response.headers.get('request-id', 'unknown')}"
        )
    return response.json()


def verify_response(response, passage):
    if response.get("stop_reason") != "end_turn":
        raise ValueError(f"Incomplete or refused response: {response.get('stop_reason')}")
    blocks = [b["text"] for b in response.get("content", []) if b.get("type") == "text"]
    raw = json.loads("".join(blocks))
    result = validate_evidence(raw, passage["target"], passage["start_char"])
    for observation in result["observations"]:
        if observation["feature"] == "opening" and not passage["target_is_start"]:
            raise ValueError("Opening observation outside video opening")
        if observation["feature"] == "closing" and not passage["target_is_end"]:
            raise ValueError("Closing observation outside video ending")
    return result


def build_pack(results, expected_passages):
    feature_videos = defaultdict(set)
    exemplars, opinions = [], []
    for result in results:
        for observation in result["annotation"]["observations"]:
            # Keep ambiguous and sponsor observations in raw annotations, never in the pack.
            if (
                observation["speaker"] != "creator"
                or observation["context"] == "sponsor"
                or observation["confidence"] == "low"
            ):
                continue
            entry = {**observation, **result["source"]}
            if observation["feature"] == "expressed_opinion":
                opinions.append(entry)
            else:
                exemplars.append(entry)
                feature_videos[observation["feature"]].add(result["source"]["video_id"])
    return {
        "status": "UNREVIEWED CANDIDATES — not a validated creator profile",
        "completed_passages": len(results),
        "total_passages": expected_passages,
        "coverage_complete": len(results) == expected_passages,
        "feature_evidence": {
            feature: {"distinct_videos": len(videos), "video_ids": sorted(videos)}
            for feature, videos in sorted(feature_videos.items())
        },
        "exemplar_candidates": exemplars,
        "documented_opinion_candidates": opinions,
        "limitations": [
            "Quote matching verifies provenance, not interpretation or speaker identity",
            "Feature counts are not calibrated style probabilities",
            "No inferred worldview, predictions, or negative constraints",
            "Review all candidates before using them for generation",
        ],
    }


def verified_result(response, passage):
    fields = ("video_id", "channel_id", "title", "published_at", "passage_id", "transcript_hash")
    return {
        "source": {k: passage[k] for k in fields},
        "annotation": verify_response(response, passage),
        "response": response,
    }


def run(args, caller=call_claude):
    records = load_records(args.db, args.channel_id)
    training, holdout = select_sample(records, args.videos, args.holdout)
    passages = schedule_passages(training, args.words)
    rubric = PROMPT_PATH.read_text(encoding="utf-8")
    manifest = {
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "schema_hash": fingerprint(Annotation.model_json_schema()),
        "rubric_hash": fingerprint(rubric),
        "model": args.model,
        "words_per_passage": args.words,
        "max_output_tokens": args.max_output_tokens,
        "channel_id": args.channel_id,
        "sampling": "Alternating recent/popular; hash-ranked whole-video holdout. Production modes need manual review.",
        "extraction_videos": [
            {k: v for k, v in r.items() if k != "text"}
            | {"transcript_hash": fingerprint(r["text"])}
            for r in training
        ],
        "holdout_videos": [
            {k: v for k, v in r.items() if k != "text"}
            | {"transcript_hash": fingerprint(r["text"])}
            for r in holdout
        ],
        "total_passages": len(passages),
    }
    directory = Path(args.output) / fingerprint(manifest)[:20]
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "manifest.json", manifest)
    write_json(directory / "annotation.schema.json", Annotation.model_json_schema())
    write_json(directory / "style_statistics.json", corpus_statistics(training))
    results = []
    pending = []
    for passage in passages:
        cache_key = fingerprint(
            {
                "passage": passage,
                "model": args.model,
                "rubric_hash": manifest["rubric_hash"],
                "schema_hash": manifest["schema_hash"],
                "pipeline_version": PIPELINE_VERSION,
                "max_output_tokens": args.max_output_tokens,
            }
        )
        path = Path(args.output) / "annotation_cache" / f"{cache_key}.json"
        if path.exists():
            result = json.loads(path.read_text(encoding="utf-8"))
            # Re-check cached evidence instead of trusting edited/corrupt result files.
            results.append(verified_result(result["response"], passage))
        else:
            pending.append((passage, path))
    write_json(directory / "next_passages.json", [p for p, _ in pending[: args.max_calls]])
    print(
        f"Pilot: {len(training)} extraction videos, {len(holdout)} held out, {len(passages)} passages"
    )
    print(
        f"Saved: {len(results)}; pending: {len(pending)}; this run: at most {min(args.max_calls, len(pending))} API calls"
    )
    failures = 0
    if args.execute:
        if not args.model:
            raise ValueError(
                "Set ANTHROPIC_MODEL or pass --model with a structured-output-capable model ID"
            )
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key or api_key == "your_anthropic_api_key_here":
            raise ValueError(
                "Set ANTHROPIC_API_KEY in .env or the environment; never pass it on the command line"
            )
        for passage, path in pending[: args.max_calls]:
            try:
                response = caller(api_key, args.model, rubric, passage, args.max_output_tokens)
            except (requests.RequestException, RuntimeError) as error:
                # No response body or request headers: avoid printing sensitive details.
                print(
                    f"API request failed ({type(error).__name__}); stopping. Completed annotations are saved.",
                    file=sys.stderr,
                )
                failures += 1
                break
            # Record usage before validation: rejected responses still cost tokens.
            with (directory / "usage.jsonl").open("a", encoding="utf-8") as log:
                log.write(
                    json.dumps(
                        {
                            "time": datetime.now(UTC).isoformat(),
                            "passage_id": passage["passage_id"],
                            "request_id": response.get("id"),
                            "usage": response.get("usage", {}),
                        }
                    )
                    + "\n"
                )
            try:
                result = verified_result(response, passage)
            except (ValueError, KeyError, TypeError) as error:
                write_json(
                    directory / "rejected" / path.name, {"response": response, "reason": str(error)}
                )
                print(f"Rejected {passage['passage_id']}: {error}", file=sys.stderr)
                failures += 1
                continue
            write_json(path, result)
            results.append(result)
            print(
                f"Saved {passage['passage_id']}: {len(result['annotation']['observations'])} observations"
            )
    write_json(directory / "persona_pack_candidates.json", build_pack(results, len(passages)))
    write_json(directory / "annotations.json", results)
    print(f"Artifacts: {directory.resolve()}")
    if not args.execute:
        print("DRY RUN: no API calls. Inspect the sample, then use --execute to annotate.")
    return 1 if failures else 0


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(DB_PATH))
    parser.add_argument("--list-channels", action="store_true")
    parser.add_argument("--channel-id")
    parser.add_argument(
        "--videos", type=positive, default=20, help="total sample including held-out videos"
    )
    parser.add_argument("--holdout", type=positive, default=4)
    parser.add_argument(
        "--words", type=positive, default=450, help="approximate words, not model tokens"
    )
    parser.add_argument("--model", default=os.environ.get("ANTHROPIC_MODEL"))
    parser.add_argument("--max-calls", type=positive, default=5)
    parser.add_argument("--max-output-tokens", type=positive, default=3000)
    parser.add_argument("--output", type=Path, default=ROOT / "extraction_runs")
    parser.add_argument(
        "--execute", action="store_true", help="send passages to Anthropic; otherwise offline only"
    )
    args = parser.parse_args()
    try:
        if args.list_channels:
            for channel, videos, usable in channel_coverage(args.db):
                print(f"{channel}: {usable}/{videos} nonempty transcripts")
            return 0
        if not args.channel_id:
            parser.error("--channel-id is required unless --list-channels is used")
        return run(args)
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
