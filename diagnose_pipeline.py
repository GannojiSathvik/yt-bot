"""Report local transcript coverage or check one YouTube video without saving it."""

import argparse
import sqlite3

from config import DB_PATH
from storage import channel_status
from transcript_fetch import OK, build_ytt_api, fetch_transcript


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--db", default=DB_PATH)
    group.add_argument("--video", help="Fetch one live transcript by video ID")
    args = parser.parse_args()
    if args.video:
        text, status = fetch_transcript(build_ytt_api(), args.video)
        print(f"{args.video}: {status} ({len(text)} characters)")
        return 0 if status == OK else 1
    try:
        for channel, videos, usable, pending, failed, unavailable in channel_status(args.db):
            print(
                f"{channel}: {usable}/{videos} nonempty transcripts · pending {pending} · retryable {failed} · unavailable {unavailable}"
            )
    except sqlite3.Error as error:
        parser.error(f"{error}. Run ingestion first or check --db.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
