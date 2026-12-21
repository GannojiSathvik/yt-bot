import json
import tempfile
import unittest
from pathlib import Path

from caption_input import load_manifest


class CaptionInputTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name) / "input"
        root.mkdir()
        self.path = root / "manifest.json"
        self.file = root / "track.json"
        self.entry = dict(video_id="a", track_key="en", language="en", path="track.json")
        self.cue = dict(start_ms=0, end_ms=1000, text=" Hello ")
        self.file.write_text(json.dumps([self.cue]))

    def load(self, **updates):
        data = dict(channel_id="one", permission_ref="demo", tracks=[self.entry])
        self.path.write_text(json.dumps(data | updates))
        return load_manifest(self.path, "one")

    def test_original_bytes_and_order_preserved(self):
        data = json.dumps(
            [self.cue, dict(self.cue, start_ms=800, text="世界")], ensure_ascii=False, indent=2
        ).encode()
        self.file.write_bytes(data)
        (track,) = self.load()
        self.assertEqual(track.original, data)
        self.assertEqual(track.cues, [(0, 1000, " Hello "), (800, 1000, "世界")])
        self.assertEqual(track.permission_ref, "demo")

    def test_scope_and_identity(self):
        for updates in (
            dict(channel_id="two"),
            dict(permission_ref=" "),
            dict(tracks=[]),
            dict(tracks=[dict(self.entry, channel_id="two")]),
            dict(tracks=[self.entry, self.entry]),
            dict(tracks=[None]),
            dict(tracks=[dict(self.entry, language=1)]),
        ):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                self.load(**updates)

    def test_no_path_escape(self):
        outside = self.path.parent.parent / "outside.json"
        outside.write_bytes(self.file.read_bytes())
        (self.path.parent / "link").symlink_to(outside)
        for path in ("../outside.json", "link", str(self.file), "missing"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.load(tracks=[dict(self.entry, path=path)])

    def test_reject_bad_cues(self):
        for update in (
            dict(start_ms=True),
            dict(start_ms=-1),
            dict(end_ms=0),
            dict(end_ms=1.1),
            dict(end_ms=2**63),
            dict(text=" "),
            dict(text=None),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.file.write_text(json.dumps([self.cue | update]))
                self.load()

    def test_malformed_input(self):
        for data in (
            b"[]",
            b"{}",
            b"\xff",
            b"[{",
            b'[{"text":"a","text":"b","start_ms":0,"end_ms":1}]',
            json.dumps([dict(self.cue, start_ms=1), self.cue]).encode(),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.file.write_bytes(data)
                self.load()
