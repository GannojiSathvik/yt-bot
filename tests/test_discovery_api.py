import unittest
from unittest.mock import Mock, patch

import requests

from youtube_api import YouTubeError, get_channel_info, get_video_ids, get_video_stats


@patch("youtube_api.requests.get")
class DiscoveryTests(unittest.TestCase):
    def test_malformed_pages_are_not_empty_inventories(self, get):
        for page in (None, {}, {"items": None}, {"items": [{}]}, {"items": [], "nextPageToken": 1}):
            get.return_value.json.return_value = page
            with self.assertRaises(YouTubeError):
                get_video_ids("key", "p")
        get.return_value.json.return_value = {"items": []}
        self.assertEqual(get_video_ids("key", "p"), [])

    def test_channel_mismatch(self, get):
        get.return_value.json.return_value = {
            "items": [{"id": "other", "contentDetails": {"relatedPlaylists": {"uploads": "x"}}}]
        }
        with self.assertRaises(YouTubeError):
            get_channel_info("key", "expected")

    def test_strict_channel_and_unknown_counts(self, get):
        item = {
            "id": "v",
            "snippet": {"title": "video", "publishedAt": "2026-12-20T00:00:00Z"},
            "contentDetails": {"duration": "PT1M"},
        }
        get.return_value.json.return_value = {"items": [item]}

        def read():
            return get_video_stats("key", ["v"], "c", strict=True)[0]

        with self.assertRaises(YouTubeError):
            read()
        item["snippet"]["channelId"] = "c"
        item["statistics"] = {"viewCount": "0"}
        self.assertEqual(read()["view_count"], 0)
        self.assertIsNone(read()["like_count"])
        item["statistics"]["viewCount"] = "-1"
        with self.assertRaises(YouTubeError):
            read()
        item["id"] = "wrong"
        item.pop("statistics")
        with self.assertRaises(YouTubeError):
            read()

    @patch("youtube_api.time.sleep")
    def test_retry_then_recover(self, sleep, get):
        ok = Mock()
        ok.json.return_value = {"items": []}
        get.side_effect = [
            requests.Timeout(),
            requests.HTTPError(response=Mock(status_code=503)),
            ok,
        ]
        self.assertEqual(get_video_ids("key", "p"), [])
        self.assertEqual(sleep.call_count, 2)

    @patch("youtube_api.time.sleep")
    def test_timeout_bounded_quota_not_retried_and_key_hidden(self, sleep, get):
        for status, attempts in [(403, 1), (429, 1), (503, 3)]:
            get.reset_mock()
            get.side_effect = requests.HTTPError("?key=hidden", response=Mock(status_code=status))
            with self.assertRaises(YouTubeError) as exc:
                get_video_ids("hidden", "p")
            self.assertNotIn("hidden", str(exc.exception))
            self.assertEqual(get.call_count, attempts)
