"""Check inventory publication against PostgreSQL with synthetic YouTube pages."""

from unittest.mock import patch

import psycopg

from discover_channel import discover, purge_expired
from youtube_api import YouTubeError


def check_discovery(env):
    primary, secondary = "UC" + "a" * 22, "UC" + "b" * 22
    first, hidden, new, other = (c * 11 for c in "abcd")
    titles = {first: "Original", new: "New lesson", other: "Other channel"}
    uploads = [first, hidden]
    interrupted = False

    def api(url, params):
        endpoint = url.rsplit("/", 1)[-1]
        if endpoint == "channels":
            channel = params["id"]
            return {
                "items": [
                    {
                        "id": channel,
                        "contentDetails": {"relatedPlaylists": {"uploads": "UU" + channel[2:]}},
                    }
                ]
            }
        if endpoint == "playlistItems":
            if params["playlistId"] == "UU" + secondary[2:]:
                ids = [other]
            elif not params.get("pageToken"):
                return {
                    "items": [{"contentDetails": {"videoId": uploads[0]}}],
                    "nextPageToken": "second",
                }
            elif interrupted:
                raise YouTubeError("Interrupted on second page")
            else:
                ids = uploads[1:]
            return {"items": [{"contentDetails": {"videoId": v}} for v in ids]}
        assert endpoint == "videos"
        return {
            "items": [
                {
                    "id": v,
                    "snippet": {
                        "channelId": secondary if v == other else primary,
                        "publishedAt": "2025-06-01T12:00:00Z",
                        "title": titles[v],
                    },
                    "statistics": {"viewCount": "43"},
                    "contentDetails": {"duration": "PT4M"},
                }
                for v in params["id"].split(",")
                if v != hidden
            ]
        }

    with (
        psycopg.connect(
            host=env["PGHOST"], dbname=env["PGDATABASE"], user=env["PGUSER"], autocommit=True
        ) as conn,
        patch("youtube_api.youtube_get", side_effect=api),
    ):

        def inventory(channel):
            return conn.execute(
                "SELECT video_id,title FROM youtube_inventory WHERE channel_id=%s ORDER BY video_id",
                (channel,),
            ).fetchall()

        def latest():
            return conn.execute(
                "SELECT status FROM youtube_discovery WHERE channel_id=%s ORDER BY run_id DESC LIMIT 1",
                (primary,),
            ).fetchone()[0]

        discover(conn, "fixture", secondary)
        for _ in range(2):
            discover(conn, "fixture", primary)
            assert inventory(primary) == [(first, "Original"), (hidden, None)]
            assert latest() == "complete"

        uploads[:] = [new, first]
        titles[first] = "Revised"
        interrupted = True
        try:
            discover(conn, "fixture", primary)
        except YouTubeError:
            pass
        else:
            raise AssertionError("An incomplete playlist appeared successful")
        assert latest() == "failed"
        assert inventory(primary) == [(first, "Original"), (hidden, None)]
        interrupted = False
        discover(conn, "fixture", primary)
        assert latest() == "complete"
        assert inventory(primary) == [(first, "Revised"), (new, "New lesson")]
        assert inventory(secondary) == [(other, "Other channel")]
        with psycopg.connect(
            host=env["PGHOST"], dbname=env["PGDATABASE"], user=env["PGUSER"], autocommit=True
        ) as competing:
            competing.execute("SELECT pg_advisory_lock(1984,hashtext(%s))", (primary,))
            try:
                discover(conn, "fixture", primary)
            except YouTubeError as exc:
                assert "already" in str(exc) or "Another discovery" in str(exc)
            else:
                raise AssertionError("Concurrent channel refresh unexpectedly started")
        conn.execute(
            "UPDATE youtube_discovery SET started_at=now()-interval '31 days' WHERE channel_id=%s",
            (secondary,),
        )
        assert inventory(secondary) == []
        assert purge_expired(conn) == 1
        assert inventory(primary) == [(first, "Revised"), (new, "New lesson")]
        assert (
            conn.execute(
                "SELECT count(*) FROM youtube_video_cache WHERE video_id=%s", (other,)
            ).fetchone()[0]
            == 0
        )
    print("PASS: overlapping run rejected, expired inventory hidden and purged")
    print(
        "PASS: discovery pagination, missing metadata, replay, partial failure, recovery and scope"
    )
