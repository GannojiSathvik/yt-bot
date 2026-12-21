"""Shared transcript fetching for ingestion, recovery and diagnostics."""

import http.cookiejar
import os
import time

import requests
from youtube_transcript_api import (
    AgeRestricted,
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
    YouTubeTranscriptApi,
    YouTubeTranscriptApiException,
)

from config import COOKIES_PATH

PERMANENT_ERRORS = (TranscriptsDisabled, NoTranscriptFound, AgeRestricted, VideoUnavailable)
OK = "ok"
NO_TRANSCRIPT = "no_transcript"
BLOCKED = "blocked"


class TranscriptSession(requests.Session):
    """Bound transcript API calls even when the library supplies no timeout."""

    def request(self, method, url, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = (5, 30)
        return super().request(method, url, **kwargs)


def build_ytt_api(cookies_path: str = COOKIES_PATH) -> YouTubeTranscriptApi:
    session = TranscriptSession()
    if os.path.exists(cookies_path):
        jar = http.cookiejar.MozillaCookieJar(cookies_path)
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
        except OSError:
            pass  # Optional cookies may be unreadable or invalid.
        else:
            session.cookies = jar
    return YouTubeTranscriptApi(http_client=session)


def _extract_text(ytt_api: YouTubeTranscriptApi, video_id: str) -> str:
    """Try every available track before treating a fetch failure as retryable."""
    failure = None
    for track in ytt_api.list(video_id):
        try:
            snippets = track.fetch()
        except PERMANENT_ERRORS:
            continue
        except (YouTubeTranscriptApiException, requests.RequestException) as error:
            failure = error
            continue
        text = " ".join(s["text"] if isinstance(s, dict) else s.text for s in snippets).strip()
        if text:
            return text
    if failure is not None:
        raise failure
    return ""


def fetch_transcript(
    ytt_api: YouTubeTranscriptApi,
    video_id: str,
    max_retries: int = 4,
    base_delay: float = 2.0,
) -> tuple[str, str]:
    """Return text and status. Retry transport and provider failures with backoff."""
    for attempt in range(max_retries):
        try:
            text = _extract_text(ytt_api, video_id)
            return text, OK if text else NO_TRANSCRIPT
        except PERMANENT_ERRORS:
            return "", NO_TRANSCRIPT
        except (YouTubeTranscriptApiException, requests.RequestException):
            if attempt + 1 < max_retries:
                time.sleep(base_delay * 2**attempt)
    return "", BLOCKED
