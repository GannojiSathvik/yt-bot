"""Offline checks for caption fetching, persistence and recovery."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

import storage
import transcript_fetch as tf
from storage import videos_needing_transcripts


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.track = Mock()
        self.api.list.return_value = [self.track]

    @patch("transcript_fetch.time.sleep")
    def test_track_timeout_retries_then_reports_blocked(self, sleep):
        self.track.fetch.side_effect = requests.Timeout()
        self.assertEqual(tf.fetch_transcript(self.api, "v", max_retries=2), ("", tf.BLOCKED))
        self.assertEqual(self.track.fetch.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_alternate_track_can_succeed(self):
        self.track.fetch.side_effect = requests.Timeout()
        alternate = Mock()
        alternate.fetch.return_value = [SimpleNamespace(text="hello")]
        self.api.list.return_value.append(alternate)
        self.assertEqual(tf.fetch_transcript(self.api, "v"), ("hello", tf.OK))
        self.api.list.assert_called_once_with("v")

    def test_blank_track_is_missing(self):
        self.track.fetch.return_value = [{"text": " \t "}]
        self.assertEqual(tf.fetch_transcript(self.api, "v"), ("", tf.NO_TRANSCRIPT))

    def test_disabled_captions_skip_retry(self):
        self.api.list.side_effect = tf.TranscriptsDisabled("v")
        self.assertEqual(tf.fetch_transcript(self.api, "v"), ("", tf.NO_TRANSCRIPT))
        self.api.list.assert_called_once_with("v")


class StorageTests(unittest.TestCase):
    def test_failed_refetch_preserves_existing_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            with patch.object(storage, "DB_PATH", path):
                storage.init_db()
                videos = [
                    dict(
                        video_id=v,
                        channel_id="c",
                        title=v,
                        published_at="",
                        view_count=0,
                        like_count=0,
                        duration="",
                    )
                    for v in ("a", "b")
                ]
                with closing(sqlite3.connect(path)) as db:
                    db.execute("PRAGMA foreign_keys = ON")
                    storage.save_videos(db, videos)
                    storage.save_attempt(db, "a", "saved", tf.OK)
                    storage.save_videos(db, videos)
                    storage.save_attempt(db, "a", "", tf.BLOCKED)
            with closing(storage.connect_source(path)) as conn:
                self.assertEqual(videos_needing_transcripts(conn), ["b"])
                self.assertEqual(
                    conn.execute("SELECT * FROM captions").fetchall(), [("a", "saved")]
                )
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("DELETE FROM captions")
            self.assertEqual(storage.channel_coverage(path), [("c", 2, 1)])
