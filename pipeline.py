"""Resumable channel ingestion and caption recovery."""

import sqlite3
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass

import storage
import transcript_fetch as tf
from youtube_api import YouTubeError, get_channel_info, get_video_ids, get_video_stats

MAX_CONSECUTIVE_FAILURES = 3


@dataclass
class SyncResult:
    channel_id: str
    discovered: int
    saved: int
    queued: int
    counts: Counter

    @property
    def remaining(self):
        return self.queued - self.counts.total()


def fetch_pending(conn, video_ids, *, delay=0.6, on_progress=None):
    """Shared by the UI and CLI. Stop a sustained failure from hitting the entire channel."""
    counts = Counter()
    if not video_ids:
        return counts
    api = tf.build_ytt_api()
    consecutive_failures = 0
    for index, video_id in enumerate(video_ids, 1):
        text, status = tf.fetch_transcript(api, video_id)
        storage.save_attempt(conn, video_id, text, status)
        counts[status] += 1
        if on_progress:
            on_progress(index, len(video_ids), video_id, status)
        consecutive_failures = consecutive_failures + 1 if status == tf.BLOCKED else 0
        if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            break
        if delay and index < len(video_ids):
            time.sleep(delay)
    return counts


def sync_channel(api_key, channel_input, *, delay=0.6, on_progress=None):
    """Refresh metadata and fetch only outstanding captions for accessible uploads."""
    channel = get_channel_info(api_key, channel_input)
    if not channel:
        raise YouTubeError("Channel not found. Check the ID or handle.")
    channel_id = channel["channel_id"]
    video_ids = get_video_ids(api_key, channel["uploads_playlist_id"])
    videos = get_video_stats(api_key, video_ids, channel_id)
    accessible = {v["video_id"] for v in videos}
    storage.init_db()
    with closing(sqlite3.connect(storage.DB_PATH)) as conn:
        storage.save_videos(conn, videos)
        pending = [
            vid for vid in storage.videos_needing_transcripts(conn, channel_id) if vid in accessible
        ]
        counts = fetch_pending(conn, pending, delay=delay, on_progress=on_progress)
    return SyncResult(channel_id, len(video_ids), len(videos), len(pending), counts)
