"""Offline end-to-end sync, restart and recovery tests."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pipeline
import storage
import transcript_fetch as tf
from youtube_api import YouTubeError, get_video_ids, get_video_stats


class PipelineTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "fixture.db"
        self.enterContext(patch.object(storage, "DB_PATH", self.path))
        self.enterContext(
            patch(
                "pipeline.get_channel_info",
                return_value={"channel_id": "c", "uploads_playlist_id": "p"},
            )
        )
        self.ids = list("abcd")
        self.enterContext(patch("pipeline.get_video_ids", return_value=self.ids))
        self.rows = [
            dict(
                video_id=v,
                channel_id="c",
                title=v,
                published_at="",
                view_count=1,
                like_count=0,
                duration="PT3M",
            )
            for v in self.ids
        ]
        self.enterContext(patch("pipeline.get_video_stats", return_value=self.rows))
        self.build = self.enterContext(patch("transcript_fetch.build_ytt_api"))
        self.fetch = self.enterContext(patch("transcript_fetch.fetch_transcript"))

    def sync(self):
        return pipeline.sync_channel("key", "@test", delay=0)

    def test_interrupted_run_resumes_without_downloading_saved_text(self):
        self.fetch.side_effect = [("saved", tf.OK), KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.assertEqual(storage.channel_coverage(self.path), [("c", 4, 1)])
        self.fetch.reset_mock()
        self.fetch.side_effect = [("new", tf.OK)] * 3
        self.rows[0]["title"] = "updated"
        result = self.sync()
        self.assertEqual([call.args[1] for call in self.fetch.call_args_list], list("bcd"))
        self.assertEqual(result.remaining, 0)
        self.build.reset_mock()
        self.assertEqual(self.sync().queued, 0)
        self.build.assert_not_called()
        with closing(storage.connect_source(self.path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT title, full_transcript FROM videos JOIN captions USING(video_id) WHERE video_id='a'"
                ).fetchone(),
                ("updated", "saved"),
            )

    def test_consecutive_failures_pause_and_leave_untried_videos_first(self):
        self.fetch.return_value = ("", tf.BLOCKED)
        result = self.sync()
        self.assertEqual(storage.channel_status(self.path), [("c", 4, 0, 1, 3, 0)])
        self.assertEqual(result.remaining, 1)
        self.assertEqual(result.counts[tf.BLOCKED], 3)
        with closing(storage.connect_source(self.path)) as db:
            self.assertEqual(storage.videos_needing_transcripts(db, limit=1), ["d"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM captions").fetchone(), (0,))

    def test_recovery_distinguishes_unavailable_and_retryable_tracks(self):
        self.fetch.side_effect = [
            ("", tf.NO_TRANSCRIPT),
            ("", tf.BLOCKED),
            ("text", tf.OK),
            ("more", tf.OK),
        ]
        self.sync()
        with closing(sqlite3.connect(self.path)) as db:
            storage.save_videos(db, [self.rows[0] | {"channel_id": "other", "video_id": "x"}])
            self.assertEqual(storage.videos_needing_transcripts(db, "c"), ["b"])
            self.assertEqual(
                storage.videos_needing_transcripts(db, "c", include_unavailable=True), ["a", "b"]
            )
            self.assertEqual(storage.videos_needing_transcripts(db, "other"), ["x"])
        self.fetch.side_effect = [("recovered", tf.OK)]
        self.assertEqual(self.sync().queued, 1)
        self.assertEqual(storage.channel_coverage(self.path), [("c", 4, 3), ("other", 1, 0)])

    def test_legacy_blank_caption_is_eligible_and_good_text_is_preserved(self):
        storage.init_db()
        with closing(sqlite3.connect(self.path)) as db, db:
            storage.save_videos(db, self.rows)
            db.execute("DROP TABLE transcript_attempts")
            db.executemany("INSERT INTO captions VALUES (?,?)", [("a", "original"), ("b", " \n\t")])
        self.assertEqual(storage.channel_status(self.path), [("c", 4, 1, 3, 0, 0)])
        self.fetch.side_effect = [("repaired", tf.OK)] * 3
        self.assertEqual(self.sync().queued, 3)
        self.assertEqual(storage.channel_coverage(self.path), [("c", 4, 4)])


class YouTubeTests(unittest.TestCase):
    @patch("youtube_api.youtube_get")
    def test_playlist_deduplicates_overlapping_pages(self, get):
        get.side_effect = [
            {"items": [{"contentDetails": {"videoId": "v"}}], "nextPageToken": "p"},
            {"items": [{"contentDetails": {"videoId": "v"}}]},
        ]
        self.assertEqual(get_video_ids("key", "uploads"), ["v"])
        self.assertEqual(get.call_args.args[1]["pageToken"], "p")

    @patch("youtube_api.youtube_get")
    def test_repeated_page_token_aborts(self, get):
        get.return_value = {"nextPageToken": "p"}
        with self.assertRaises(YouTubeError):
            get_video_ids("key", "uploads")
        self.assertEqual(get.call_count, 2)

    @patch("youtube_api.youtube_get")
    def test_metadata_batches_and_channel_validation(self, get):
        get.return_value = {"items": []}
        get_video_stats("key", [str(i) for i in range(51)], "c")
        self.assertEqual(
            [len(call.args[1]["id"].split(",")) for call in get.call_args_list], [50, 1]
        )
        get.return_value = {"items": [{"id": "v", "snippet": {"channelId": "other"}}]}
        with self.assertRaises(YouTubeError):
            get_video_stats("key", ["v"], "c")
