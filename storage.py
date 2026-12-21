"""SQLite storage shared by the UI and command-line tools."""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from config import DB_PATH


def connect_source(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def channel_status(path):
    """Report coverage even for older databases that have no attempt history."""
    with closing(connect_source(path)) as db:
        has_history = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transcript_attempts'"
        ).fetchone()
        history = (
            "SELECT video_id, status FROM transcript_attempts"
            if has_history
            else "SELECT NULL AS video_id, NULL AS status WHERE 0"
        )
        return db.execute(f"""
            WITH history AS ({history}), outcomes AS (
                SELECT v.channel_id, CASE
                    WHEN TRIM(COALESCE(c.full_transcript, ''), ' ' || char(9,10,13)) != '' THEN 'ok'
                    WHEN a.status IN ('blocked', 'no_transcript') THEN a.status
                    ELSE 'pending' END AS outcome
                FROM videos v LEFT JOIN captions c ON c.video_id = v.video_id
                LEFT JOIN history a ON a.video_id = v.video_id
            )
            SELECT channel_id, COUNT(*), SUM(outcome='ok'), SUM(outcome='pending'),
                   SUM(outcome='blocked'), SUM(outcome='no_transcript')
            FROM outcomes GROUP BY channel_id ORDER BY channel_id
        """).fetchall()


def channel_coverage(path):
    return [row[:3] for row in channel_status(path)]


def init_db() -> None:
    """Initialize the SQLite database and create necessary tables."""
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                video_id TEXT PRIMARY KEY,
                channel_id TEXT,
                title TEXT,
                published_at TEXT,
                view_count INTEGER,
                like_count INTEGER,
                duration TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS captions (
                video_id TEXT PRIMARY KEY,
                full_transcript TEXT,
                FOREIGN KEY(video_id) REFERENCES videos(video_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS transcript_attempts (
                video_id TEXT PRIMARY KEY REFERENCES videos(video_id),
                status TEXT NOT NULL CHECK(status IN ('ok', 'no_transcript', 'blocked')),
                attempted_at INTEGER NOT NULL
            )
        """)


def save_videos(conn, videos):
    """Refresh metadata without replacing parent rows referenced by captions."""
    with conn:
        conn.executemany(
            """
            INSERT INTO videos
                (video_id, channel_id, title, published_at, view_count, like_count, duration)
            VALUES (:video_id, :channel_id, :title, :published_at, :view_count, :like_count, :duration)
            ON CONFLICT(video_id) DO UPDATE SET
                channel_id = excluded.channel_id, title = excluded.title,
                published_at = excluded.published_at, view_count = excluded.view_count,
                like_count = excluded.like_count, duration = excluded.duration
        """,
            videos,
        )


def videos_needing_transcripts(conn, channel_id=None, limit=None, include_unavailable=False):
    """Prioritize unattempted videos, then the oldest failures across repeated batches."""
    sql = """
        SELECT v.video_id
        FROM videos v
        LEFT JOIN captions c ON v.video_id = c.video_id
        LEFT JOIN transcript_attempts a ON a.video_id = v.video_id
        WHERE TRIM(COALESCE(c.full_transcript, ''), ' ' || char(9,10,13)) = ''
    """
    params = []
    if not include_unavailable:
        sql += " AND COALESCE(a.status, '') != 'no_transcript'"
    if channel_id is not None:
        sql += " AND v.channel_id = ?"
        params.append(channel_id)
    sql += " ORDER BY a.attempted_at, v.published_at DESC, v.video_id"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return [row[0] for row in conn.execute(sql, params)]


def save_attempt(conn, video_id, text, status):
    """Commit the outcome and any usable text together before the next network call."""
    if (status == "ok") != bool(text.strip()):
        raise ValueError("Transcript status does not match the supplied text")
    with conn:
        if status == "ok":
            conn.execute(
                """
                INSERT INTO captions (video_id, full_transcript) VALUES (?, ?)
                ON CONFLICT(video_id) DO UPDATE SET full_transcript = excluded.full_transcript
            """,
                (video_id, text),
            )
        conn.execute(
            """
            INSERT INTO transcript_attempts (video_id, status, attempted_at) VALUES (?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                status = excluded.status, attempted_at = excluded.attempted_at
        """,
            (video_id, status, time.time_ns()),
        )
