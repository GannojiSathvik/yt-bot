"""Refresh one YouTube uploads inventory without changing any caption data."""

import argparse
import os

import psycopg

import youtube_api as api
from config import YOUTUBE_API_KEY


def purge_expired(conn):
    return conn.execute(
        "DELETE FROM youtube_discovery WHERE started_at <= now() - interval '720 hours'"
    ).rowcount


def discover(conn, api_key: str, channel_input: str):
    """Use a dedicated autocommit connection. Publish only after the last page succeeds."""
    if not conn.autocommit:
        raise ValueError("Discovery requires an autocommit connection")
    source = channel_input.strip()
    if not source or "," in source or source == "@":
        raise ValueError("Supply one channel ID or @handle")
    purge_expired(conn)
    info = api.get_channel_info(api_key, source)
    if not info:
        raise api.YouTubeError("Channel not found")
    channel = info["channel_id"]
    # A session lock survives short transactions but is released on disconnect.
    locked = conn.execute("SELECT pg_try_advisory_lock(1984, hashtext(%s))", (channel,)).fetchone()[
        0
    ]
    if not locked:
        raise api.YouTubeError("Another discovery is running for this channel")
    try:
        conn.execute(
            """UPDATE youtube_discovery SET status='failed',finished_at=clock_timestamp()
               WHERE channel_id=%s AND status='running'""",
            (channel,),
        )
        run_id = conn.execute(
            "INSERT INTO youtube_discovery(channel_id) VALUES (%s) RETURNING run_id",
            (channel,),
        ).fetchone()[0]
        try:
            ids = api.get_video_ids(api_key, info["uploads_playlist_id"])
            rows = api.get_video_stats(api_key, ids, channel, strict=True)
            metadata = {row["video_id"]: row for row in rows}
            with conn.transaction(), conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO youtube_video_cache
                       (run_id,video_id,title,published_at,duration,view_count,like_count)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        (
                            run_id,
                            vid,
                            row.get("title"),
                            row.get("published_at"),
                            row.get("duration"),
                            row.get("view_count"),
                            row.get("like_count"),
                        )
                        for vid in ids
                        for row in [metadata.get(vid, {})]
                    ),
                )
                cur.execute(
                    """UPDATE youtube_discovery SET status='complete',finished_at=clock_timestamp(),
                       listed=%s,available=%s WHERE run_id=%s""",
                    (len(ids), len(rows), run_id),
                )
                cur.execute(
                    """DELETE FROM youtube_video_cache v USING youtube_discovery d
                       WHERE v.run_id=d.run_id AND d.channel_id=%s AND d.run_id < %s""",
                    (channel, run_id),
                )
        except (Exception, KeyboardInterrupt):
            if not conn.closed:
                conn.execute(
                    """UPDATE youtube_discovery SET status='failed',finished_at=clock_timestamp()
                                WHERE run_id=%s AND status='running'""",
                    (run_id,),
                )
            raise
        return channel, run_id, len(ids), len(metadata)
    finally:
        if not conn.closed:
            conn.execute("SELECT pg_advisory_unlock(1984, hashtext(%s))", (channel,))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--channel", help="Channel ID or @handle")
    action.add_argument(
        "--purge-expired", action="store_true", help="Remove expired API cache only"
    )
    args = parser.parse_args()
    if not os.getenv("PGDATABASE"):
        parser.error("Set PGDATABASE to the initialized PostgreSQL database")
    if args.channel and not YOUTUBE_API_KEY:
        parser.error("Set YOUTUBE_API_KEY")
    try:
        with psycopg.connect(autocommit=True) as conn:
            if args.purge_expired:
                print(f"Purged {purge_expired(conn)} expired discovery runs")
                return
            channel, run, listed, available = discover(conn, YOUTUBE_API_KEY, args.channel)
            print(
                f"Run {run} complete for {channel}. {listed} listed, {available} with metadata, "
                f"{listed - available} unavailable."
            )
    except (api.YouTubeError, ValueError) as exc:
        parser.error(str(exc))
    except psycopg.Error as exc:
        parser.error(f"PostgreSQL {type(exc).__name__}. Check connection and discovery schema.")


if __name__ == "__main__":
    main()
