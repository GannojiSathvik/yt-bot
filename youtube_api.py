"""YouTube Data API requests. No UI or database dependencies."""

import time
from typing import Any

import requests


class YouTubeError(Exception):
    """A channel lookup or metadata request could not be completed."""


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


def youtube_get(url, params):
    """Retry temporary transport and server failures only. Never log the request URL."""
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, timeout=(5, 30))
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as error:
            status = getattr(error.response, "status_code", None)
            temporary = isinstance(error, (requests.Timeout, requests.ConnectionError))
            if attempt < 2 and (temporary or status in (500, 502, 503, 504)):
                time.sleep(0.5 * 2**attempt)
                continue
            raise YouTubeError(
                f"YouTube request failed ({type(error).__name__}). Check your key, quota and connection."
            ) from None
        except ValueError:
            raise YouTubeError("YouTube returned invalid JSON.") from None

        if not isinstance(data, dict) or not isinstance(data.get("items"), list) or "error" in data:
            raise YouTubeError("Invalid YouTube result page.")
        if not all(isinstance(item, dict) for item in data["items"]):
            raise YouTubeError("Invalid YouTube result item.")
        return data


def _text(record, *path):
    for field in path:
        record = record.get(field) if isinstance(record, dict) else None
    if not isinstance(record, str) or not record.strip() or "\x00" in record:
        raise YouTubeError(f"Invalid YouTube field: {'.'.join(path)}.")
    return record


def _count(item, field, strict):
    stats = item.get("statistics", {})
    if not isinstance(stats, dict):
        raise YouTubeError("Invalid YouTube statistics.")
    if field not in stats:
        return None if strict else 0
    value = str(stats[field])
    if not (value.isascii() and value.isdecimal() and len(value) <= 20):
        raise YouTubeError(f"Invalid YouTube statistic: {field}.")
    return int(value)


def get_channel_info(api_key: str, channel_input: str) -> dict[str, str] | None:
    """Resolve the channel ID and its Uploads playlist ID from a channel ID or handle."""
    url = f"{YOUTUBE_API_BASE}/channels"
    params = {"part": "contentDetails,id", "key": api_key}

    # Check if the input is a handle (e.g. @channel)
    if channel_input.startswith("@"):
        params["forHandle"] = channel_input
    else:
        params["id"] = channel_input

    data = youtube_get(url, params)
    items = data["items"]
    if not items:
        return None
    channel_id = _text(items[0], "id")
    if len(items) != 1 or ("id" in params and channel_id != channel_input):
        raise YouTubeError("Channel lookup did not match the requested channel.")
    return {
        "channel_id": channel_id,
        "uploads_playlist_id": _text(items[0], "contentDetails", "relatedPlaylists", "uploads"),
    }


def get_video_ids(api_key: str, playlist_id: str) -> list[str]:
    """Paginate through a playlist to extract all video IDs."""
    url = f"{YOUTUBE_API_BASE}/playlistItems"
    video_ids = []
    next_page_token = None
    seen_tokens = set()

    while True:
        params = {
            "part": "contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50,
            "key": api_key,
            "pageToken": next_page_token,
        }
        data = youtube_get(url, params)

        for item in data.get("items", []):
            video_ids.append(_text(item, "contentDetails", "videoId"))

        if "nextPageToken" not in data:
            break
        next_page_token = _text(data, "nextPageToken")
        if next_page_token in seen_tokens:
            raise YouTubeError("YouTube repeated a playlist page token.")
        seen_tokens.add(next_page_token)

    return list(dict.fromkeys(video_ids))


def get_video_stats(
    api_key: str, video_ids: list[str], channel_id: str, *, strict: bool = False
) -> list[dict[str, Any]]:
    """Fetch video metadata and statistics in batches."""
    url = f"{YOUTUBE_API_BASE}/videos"
    stats = []

    # YouTube API limits ID batches to 50 per request
    chunk_size = 50
    for i in range(0, len(video_ids), chunk_size):
        chunk = video_ids[i : i + chunk_size]
        params = {
            "part": "snippet,statistics,contentDetails",
            "id": ",".join(chunk),
            "key": api_key,
        }
        data = youtube_get(url, params)
        for item in data["items"]:
            video_id = _text(item, "id")
            snippet = item.get("snippet")
            if not isinstance(snippet, dict):
                raise YouTubeError("Missing YouTube video snippet.")
            if (
                video_id not in chunk
                or snippet.get("channelId", None if strict else channel_id) != channel_id
            ):
                raise YouTubeError("YouTube returned metadata for a different video or channel.")
            stats.append(
                {
                    "video_id": video_id,
                    "channel_id": channel_id,
                    "title": _text(snippet, "title"),
                    "published_at": _text(snippet, "publishedAt"),
                    "view_count": _count(item, "viewCount", strict),
                    "like_count": _count(item, "likeCount", strict),
                    "duration": _text(item, "contentDetails", "duration"),
                }
            )

    return list({row["video_id"]: row for row in stats}.values())
