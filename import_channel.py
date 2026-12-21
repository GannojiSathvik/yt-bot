"""Import a local manifest of permitted timed captions into PostgreSQL."""

import argparse
import os
from collections import Counter
from pathlib import Path

import psycopg

from caption_input import load_manifest
from pg_captions import save_track


def import_channel(conn, manifest: Path, channel: str):
    tracks = load_manifest(manifest, channel)
    run_id = conn.execute(
        """INSERT INTO caption_import(channel_id, expected_tracks)
           VALUES (%s, %s) RETURNING run_id""",
        (channel, len(tracks)),
    ).fetchone()[0]
    counts = Counter()
    try:
        for track in tracks:
            counts[save_track(conn, track, run_id)] += 1
        conn.execute(
            "UPDATE caption_import SET status='complete', finished_at=now() WHERE run_id=%s",
            (run_id,),
        )
    except (Exception, KeyboardInterrupt):
        if not conn.closed:
            conn.execute(
                "UPDATE caption_import SET status='failed', finished_at=now() WHERE run_id=%s",
                (run_id,),
            )
        raise
    return run_id, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, help="Expected YouTube channel ID")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    if not os.getenv("PGDATABASE"):
        parser.error("Set PGDATABASE to the initialized PostgreSQL database")
    try:
        with psycopg.connect(autocommit=True) as conn:
            run_id, counts = import_channel(conn, args.manifest, args.channel)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    except psycopg.Error as exc:
        parser.error(
            f"PostgreSQL {type(exc).__name__}: {exc.diag.message_primary or 'check connection settings'}"
        )
    print(
        f"Run {run_id} complete: {counts['new']} new, {counts['changed']} changed, {counts['unchanged']} unchanged"
    )


if __name__ == "__main__":
    main()
