"""Publish an authorized caption track atomically in PostgreSQL."""

from hashlib import sha256

from psycopg import Connection

from caption_input import Track


def save_track(conn: Connection, track: Track, run_id: int) -> str:
    """Serialize publications per track. Replaying older bytes explicitly restores that revision."""
    if not track.cues:
        raise ValueError("A caption track requires at least one cue")
    key = (track.channel_id, track.video_id, track.track_key)
    fingerprint = sha256(track.original).digest()

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO caption_track
                (provider, channel_id, video_id, track_key, language, permission_ref)
            VALUES ('youtube', %s, %s, %s, %s, %s)
            ON CONFLICT (provider, channel_id, video_id, track_key) DO NOTHING
            """,
            (*key, track.language, track.permission_ref),
        )
        cur.execute(
            """
            SELECT track_id, active_revision, language, permission_ref FROM caption_track
            WHERE provider = 'youtube' AND channel_id = %s AND video_id = %s AND track_key = %s
            FOR UPDATE
            """,
            key,
        )
        track_id, active, language, permission = cur.fetchone()
        if (language, permission) != (track.language, track.permission_ref):
            raise ValueError("Track language or permission_ref differs from the stored track")

        cur.execute(
            "SELECT revision_id FROM caption_revision WHERE track_id = %s AND fingerprint = %s",
            (track_id, fingerprint),
        )
        existing = cur.fetchone()
        if existing:
            revision = existing[0]
        else:
            cur.execute(
                """
                INSERT INTO caption_revision (track_id, original)
                VALUES (%s, %s) RETURNING revision_id
                """,
                (track_id, track.original),
            )
            revision = cur.fetchone()[0]
            cur.executemany(
                """
                INSERT INTO caption_cue (track_id, revision_id, ordinal, start_ms, end_ms, body)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                ((track_id, revision, i, *cue) for i, cue in enumerate(track.cues)),
            )

        outcome = "unchanged"
        if active != revision:
            cur.execute(
                "UPDATE caption_track SET active_revision = %s WHERE track_id = %s",
                (revision, track_id),
            )
            outcome = "new" if active is None else "changed"
        cur.execute(
            """INSERT INTO caption_import_item(run_id, track_id, revision_id, outcome)
               VALUES (%s, %s, %s, %s)""",
            (run_id, track_id, revision, outcome),
        )
        return outcome
