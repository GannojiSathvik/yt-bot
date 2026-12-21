"""Retry missing and blank captions, saving each success immediately."""

import argparse
import math
import sqlite3
from contextlib import closing
from pathlib import Path

import config
import storage
import transcript_fetch as tf
from pipeline import fetch_pending


def main():
    ap = argparse.ArgumentParser(description="Recover missing/empty transcripts.")
    ap.add_argument("--channel", help="restrict to one channel_id")
    ap.add_argument("--limit", type=int, help="only try the first N")
    ap.add_argument("--delay", type=float, default=0.6, help="seconds between videos")
    ap.add_argument(
        "--include-unavailable",
        action="store_true",
        help="also retry videos previously found to have no usable track",
    )
    args = ap.parse_args()

    if args.limit is not None and args.limit < 1:
        ap.error("--limit must be positive")
    if not math.isfinite(args.delay) or args.delay < 0:
        ap.error("--delay must be finite and nonnegative")
    if not Path(config.DB_PATH).is_file():
        ap.error("Run ingestion first to create the database.")
    storage.init_db()
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        return recover(conn, args)


def recover(conn, args):
    todo = storage.videos_needing_transcripts(
        conn, args.channel, args.limit, args.include_unavailable
    )
    print(f"{len(todo)} videos selected for recovery.")

    def report(current, total, video_id, status):
        print(f"[{current}/{total}] {video_id}: {status}")

    counts = fetch_pending(conn, todo, delay=args.delay, on_progress=report)
    print(
        f"Saved {counts[tf.OK]}, unavailable {counts[tf.NO_TRANSCRIPT]}, "
        f"retryable failures {counts[tf.BLOCKED]}, unattempted {len(todo) - counts.total()}."
    )
    if counts[tf.BLOCKED]:
        print("Wait before retrying. Saved captions will be skipped.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
