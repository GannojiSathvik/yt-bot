"""Exercise the Streamlit workflow with simulated YouTube responses."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

import config
import storage
import transcript_fetch as tf


class AppTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.db"
        self.enterContext(patch.object(config, "DB_PATH", self.path))
        self.enterContext(patch.object(storage, "DB_PATH", self.path))
        self.enterContext(patch.object(config, "YOUTUBE_API_KEY", "test-secret"))
        self.ui = AppTest.from_file(str(config.ROOT / "app.py"), default_timeout=15).run()
        self.ui.text_input[0].input("@test")
        self.ui.button[0].click()

    @patch("requests.get")
    def test_http_error_stops_without_exposing_key(self, get):
        get.side_effect = requests.HTTPError("url?key=test-secret")
        self.ui.run()
        self.assertFalse(self.ui.exception)
        self.assertNotIn("test-secret", self.ui.error[0].value)
        self.assertFalse(self.ui.success)
        self.assertIn("timeout", get.call_args.kwargs)

    @patch("transcript_fetch.build_ytt_api")
    @patch("transcript_fetch.fetch_transcript", return_value=("hello", tf.OK))
    @patch("requests.get")
    def test_only_accessible_videos_are_saved(self, get, fetch, build):
        get.return_value.json.side_effect = [
            {"items": [{"id": "c", "contentDetails": {"relatedPlaylists": {"uploads": "p"}}}]},
            {"items": [{"contentDetails": {"videoId": v}} for v in ["a", "b"]]},
            {
                "items": [
                    {
                        "id": "a",
                        "snippet": {"title": "Example", "publishedAt": "today"},
                        "statistics": {},
                        "contentDetails": {"duration": "PT1M"},
                    }
                ]
            },
        ]
        self.ui.run()
        self.assertFalse(self.ui.exception)
        fetch.assert_called_once_with(build.return_value, "a")
        self.assertEqual(storage.channel_coverage(self.path), [("c", 1, 1)])
        self.assertTrue(self.ui.success)
