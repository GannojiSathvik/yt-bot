"""Read a single channel's authorized local caption files before opening a transaction."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Track:
    channel_id: str
    video_id: str
    track_key: str
    language: str
    permission_ref: str
    original: bytes
    cues: list[tuple[int, int, str]]


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def _read(path: Path):
    if not path.is_file():
        raise ValueError(f"Expected a file: {path.name}")
    data = path.read_bytes()
    try:
        return data, json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    except ValueError as exc:
        raise ValueError(f"Invalid UTF-8 JSON in {path.name}: {exc}") from exc


def _string(record, key: str) -> str:
    value = record.get(key) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"Expected a nonempty string for {key}")
    value.encode("utf-8")
    return value if key == "text" else value.strip()


def _parse_cues(rows) -> list[tuple[int, int, str]]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty array of cues")
    cues = []
    for index, row in enumerate(rows):
        text = _string(row, "text")
        start, end = row.get("start_ms"), row.get("end_ms")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end < 2**63
            or (cues and start < cues[-1][0])
        ):
            raise ValueError(f"Invalid timing at cue {index}")
        cues.append((start, end, text))
    return cues


def load_manifest(path: Path, expected_channel: str) -> list[Track]:
    """Return all tracks or fail the whole manifest. Paths are relative to its directory."""
    path = Path(path).resolve()
    _, manifest = _read(path)
    channel = _string(manifest, "channel_id")
    if channel != expected_channel:
        raise ValueError("Manifest channel_id does not match the requested channel")
    permission = _string(manifest, "permission_ref")
    entries = manifest.get("tracks")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected a nonempty array of tracks")

    tracks = []
    identities = set()
    for item in entries:
        video = _string(item, "video_id")
        key = _string(item, "track_key")
        language = _string(item, "language")
        if item.get("channel_id", channel) != channel:
            raise ValueError("Track channel_id does not match the manifest")
        if (video, key) in identities:
            raise ValueError(f"Duplicate track {video}/{key}")
        identities.add((video, key))
        relative = Path(_string(item, "path"))
        source = (path.parent / relative).resolve()
        if relative.is_absolute() or not source.is_relative_to(path.parent):
            raise ValueError("Track path must stay inside the manifest directory")
        original, rows = _read(source)
        tracks.append(Track(channel, video, key, language, permission, original, _parse_cues(rows)))
    return tracks
