"""Black-box CLI checks for the disposable database in check_postgres.py."""

import json
import subprocess
import sys
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "import_channel.py"


def check_import(env: dict, folder: str) -> None:
    manifest = Path(folder) / "manifest.json"
    track = Path(folder) / "lesson.json"

    def sql(statement):
        return subprocess.check_output(
            ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-c", statement],
            env=env,
            text=True,
            timeout=15,
        ).splitlines()

    def run(*, channel="pilot", success=True):
        result = subprocess.run(
            [sys.executable, str(CLI), "--channel", channel, str(manifest)],
            env=env,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert (result.returncode == 0) == success, (result.stdout, result.stderr)

    def originals():
        return [
            bytes.fromhex(line)
            for line in sql("""
            SELECT encode(original, 'hex') FROM caption_revision JOIN caption_track USING (track_id)
            WHERE channel_id='pilot' ORDER BY revision_id
        """)
        ]

    def visible():
        return sql("""
            SELECT video_id, track_key, start_ms, end_ms, body FROM active_cue
            WHERE channel_id='pilot' ORDER BY ordinal
        """)

    manifest.write_text(
        json.dumps(
            {
                "channel_id": "pilot",
                "permission_ref": "synthetic-test",
                "tracks": [
                    {
                        "video_id": "lesson",
                        "track_key": "manual",
                        "language": "en",
                        "path": track.name,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    first = (
        b'[{"start_ms":0,"end_ms":800,"text":"Hello"},\n'
        b' {"start_ms":900,"end_ms":1400,"text":"Old ending"}]\n'
    )
    edited = b'[{"start_ms":50,"end_ms":850,"text":"Welcome"}]'
    track.write_bytes(first)
    run(channel="other", success=False)
    assert sql("SELECT count(*) FROM caption_track WHERE video_id='lesson'") == ["0"]

    run()
    run()
    assert originals() == [first]
    assert visible() == ["lesson|manual|0|800|Hello", "lesson|manual|900|1400|Old ending"]

    track.write_bytes(edited)
    run()
    assert originals() == [first, edited]
    assert visible() == ["lesson|manual|50|850|Welcome"]

    track.write_bytes(b'[{"start_ms":100,"end_ms":20,"text":"Bad timing"}]')
    run(success=False)

    # Force a database error during cue insertion after the new revision was staged.
    track.write_bytes(edited.replace(b"Welcome", b"Reject me"))
    sql("ALTER TABLE caption_cue ADD CONSTRAINT test_failure CHECK (body <> 'Reject me')")
    try:
        run(success=False)
    finally:
        sql("ALTER TABLE caption_cue DROP CONSTRAINT test_failure")
    assert originals() == [first, edited]
    assert visible() == ["lesson|manual|50|850|Welcome"]
    run()
    assert visible() == ["lesson|manual|50|850|Reject me"]
    print("PASS: CLI scope, byte fidelity, replay, shortening, timing, rollback and retry")

    # Fail the second track. The first must survive, and retry must reuse it.
    data = json.loads(manifest.read_text())
    data["tracks"].insert(0, dict(data["tracks"][0], video_id="intro", path="intro.json"))
    (Path(folder) / "intro.json").write_bytes(first)
    manifest.write_text(json.dumps(data))
    track.write_bytes(edited.replace(b"Welcome", b"Blocked"))
    sql("ALTER TABLE caption_cue ADD CONSTRAINT test_interrupt CHECK (body <> 'Blocked')")
    try:
        run(success=False)
    finally:
        sql("ALTER TABLE caption_cue DROP CONSTRAINT test_interrupt")
    summary = """
        SELECT status,expected_tracks,string_agg(outcome,',' ORDER BY outcome)
        FROM caption_import JOIN caption_import_item USING(run_id)
        WHERE channel_id='pilot' GROUP BY run_id ORDER BY run_id DESC LIMIT 1
    """
    assert sql(summary) == ["failed|2|new"]
    run()
    assert sql(summary) == ["complete|2|changed,unchanged"]
    assert sql("SELECT count(*) FROM caption_track WHERE channel_id='pilot'") == ["2"]
    print("PASS: partial run preserved prior commit and reused it on retry")
