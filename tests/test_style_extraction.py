"""Offline behavioral tests: evidence, isolation, failures, and paid-call resumption."""

import argparse
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from annotation_schema import Annotation, validate_evidence
from extract_style import (
    build_pack,
    call_claude,
    load_records,
    make_passages,
    run,
    select_sample,
    verify_response,
)


def observation(**changes):
    return {
        "feature": "direct_address",
        "description": "Addresses viewers directly",
        "quote": "You can try this.",
        "speaker": "creator",
        "context": "explaining",
        "confidence": "high",
        "uncertainty_reason": None,
        "topic": None,
        "expressed_position": None,
        **changes,
    }


def response(observations=None, **changes):
    return {
        "id": "mock-message",
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 100, "output_tokens": 50},
        "content": [
            {
                "type": "text",
                "text": json.dumps({"observations": observations or [], "limitations": []}),
            }
        ],
        **changes,
    }


class EvidenceTests(unittest.TestCase):
    def test_offsets_are_exact_and_timestamps_unknown(self):
        text = "Intro. You can try this. Goodbye."
        result = validate_evidence({"observations": [observation()], "limitations": []}, text, 100)
        evidence = result["observations"][0]
        self.assertEqual(evidence["start_char"], 107)
        self.assertEqual(
            text[evidence["start_char"] - 100 : evidence["end_char"] - 100], evidence["quote"]
        )
        self.assertIsNone(evidence["start_seconds"])

    def test_invented_ambiguous_and_blank_quotes_rejected(self):
        for quote, text in [
            ("invented", "real text"),
            ("yes", "yes yes"),
            ("aba", "ababa"),
            (" ", "a b"),
        ]:
            with self.subTest(quote=quote), self.assertRaises(ValueError):
                validate_evidence(
                    {"observations": [observation(quote=quote)], "limitations": []}, text
                )

    def test_uncertainty_and_opinion_contract(self):
        for item in [
            observation(confidence="medium"),
            observation(feature="expressed_opinion"),
            observation(topic="not an opinion"),
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                validate_evidence({"observations": [item], "limitations": []}, "You can try this.")

    def test_empty_annotations_valid_duplicates_removed(self):
        self.assertEqual(
            validate_evidence({"observations": [], "limitations": []}, "hi")["observations"], []
        )
        result = validate_evidence(
            {"observations": [observation(), observation()], "limitations": []}, "You can try this."
        )
        self.assertEqual(len(result["observations"]), 1)

    def test_truncated_and_refused_responses_rejected(self):
        for reason in ["max_tokens", "refusal"]:
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                verify_response(response(stop_reason=reason), {"target": "text", "start_char": 0})

    def test_context_cannot_supply_evidence(self):
        with self.assertRaises(ValueError):
            verify_response(
                response([observation()]),
                {"target": "Unrelated words", "before": "You can try this.", "start_char": 0},
            )

    def test_opening_requires_video_start(self):
        with self.assertRaises(ValueError):
            verify_response(
                response([observation(feature="opening")]),
                {
                    "target": "You can try this.",
                    "start_char": 500,
                    "target_is_start": False,
                    "target_is_end": False,
                },
            )

    def test_pack_excludes_guest_unknown_sponsor_and_low_confidence(self):
        source = {"video_id": "v1"}
        observations = [
            observation(),
            observation(speaker="guest"),
            observation(speaker="unknown"),
            observation(context="sponsor"),
            observation(confidence="low"),
        ]
        result = {"source": source, "annotation": {"observations": observations}}
        pack = build_pack([result, result], 5)
        self.assertEqual(pack["feature_evidence"]["direct_address"]["distinct_videos"], 1)
        self.assertEqual(len(pack["exemplar_candidates"]), 2)
        self.assertFalse(pack["coverage_complete"])

    def test_schema_forbids_unknown_fields(self):
        with self.assertRaises(ValueError):
            Annotation.model_validate({"observations": [], "limitations": [], "invented": True})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "source.db"
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE videos(video_id TEXT, channel_id TEXT, title TEXT, published_at TEXT, view_count INTEGER);
            CREATE TABLE captions(video_id TEXT, full_transcript TEXT);
        """)
        for i in range(8):
            channel = "selected" if i < 6 else "other"
            conn.execute(
                "INSERT INTO videos VALUES(?,?,?,?,?)",
                (f"v{i}", channel, f"Title {i}", f"2026-01-{i + 1:02d}", i),
            )
            text = "You can try this. " + " ".join(f"word{j}" for j in range(150))
            conn.execute("INSERT INTO captions VALUES(?,?)", (f"v{i}", text))
        conn.commit()
        conn.close()
        self.args = argparse.Namespace(
            db=self.db,
            channel_id="selected",
            videos=5,
            holdout=1,
            words=50,
            model="mock-model",
            max_calls=2,
            max_output_tokens=3000,
            output=self.root / "results",
            execute=False,
        )

    def invoke(self, caller):
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}),
        ):
            return run(self.args, caller=caller)

    def test_channel_isolation_and_nonoverlapping_source_spans(self):
        records = load_records(self.db, "selected")
        self.assertEqual(len(records), 6)
        record = records[0]
        passages = make_passages(record, 50)
        self.assertEqual("".join(p["target"] for p in passages), record["text"])
        for left, right in zip(passages, passages[1:]):
            self.assertEqual(left["end_char"], right["start_char"])
        for p in passages:
            self.assertEqual(record["text"][p["start_char"] : p["end_char"]], p["target"])

    def test_split_is_disjoint_deterministic_and_checks_size(self):
        records = load_records(self.db, "selected")
        train, holdout = select_sample(records, 5, 1)
        self.assertEqual((train, holdout), select_sample(records, 5, 1))
        self.assertFalse({r["video_id"] for r in train} & {r["video_id"] for r in holdout})
        with self.assertRaises(ValueError):
            select_sample(records, 20, 4)

    def test_dry_run_has_no_calls_and_source_unchanged(self):
        before = self.db.read_bytes()

        def forbidden(*args):
            self.fail("Dry run must not call API")

        self.assertEqual(self.invoke(forbidden), 0)
        self.assertEqual(before, self.db.read_bytes())
        manifest = json.loads(next(self.args.output.glob("*/manifest.json")).read_text())
        statistics = json.loads(next(self.args.output.glob("*/style_statistics.json")).read_text())
        held_out = {r["video_id"] for r in manifest["holdout_videos"]}
        self.assertFalse(held_out & {r["video_id"] for r in statistics["videos"]})

    def test_cached_source_is_rebuilt_from_current_passage(self):
        self.args.execute = True
        self.assertEqual(self.invoke(lambda *args: response()), 0)
        cache = next(self.args.output.glob("annotation_cache/*.json"))
        saved = json.loads(cache.read_text())
        saved["source"]["channel_id"] = "other"
        cache.write_text(json.dumps(saved))
        self.args.execute = False
        self.assertEqual(self.invoke(None), 0)
        results = json.loads(next(self.args.output.glob("*/annotations.json")).read_text())
        self.assertEqual([item["source"]["channel_id"] for item in results], ["selected"] * 2)

    def test_bounded_calls_resume_and_exclude_holdout(self):
        seen = []

        def fake(key, model, rubric, passage, limit):
            seen.append(passage)
            return response()

        self.args.execute = True
        self.assertEqual(self.invoke(fake), 0)
        self.assertEqual(len(seen), 2)
        self.assertEqual(self.invoke(fake), 0)
        self.assertEqual(len(seen), 4)
        self.assertEqual(len({p["passage_id"] for p in seen}), 4)
        manifest = json.loads(next(self.args.output.glob("*/manifest.json")).read_text())
        self.assertFalse(
            {r["video_id"] for r in manifest["holdout_videos"]} & {p["video_id"] for p in seen}
        )
        pack = json.loads(next(self.args.output.glob("*/persona_pack_candidates.json")).read_text())
        self.assertEqual(pack["completed_passages"], 4)

    def test_rejections_record_usage_without_becoming_successes(self):
        self.args.execute = True

        def invalid(*args):
            return response([observation(quote="This was never in the source.")])

        self.assertEqual(self.invoke(invalid), 1)
        self.assertFalse(list((self.args.output / "annotation_cache").glob("*.json")))
        usage = next(self.args.output.glob("*/usage.jsonl")).read_text().splitlines()
        self.assertEqual(len(usage), 2)
        self.assertEqual(len(list(self.args.output.glob("*/rejected/*.json"))), 2)

    def test_network_failure_stops_without_retry(self):
        self.args.execute = True
        calls = []

        def failed(*args):
            calls.append(1)
            raise requests.Timeout("simulated")

        self.assertEqual(self.invoke(failed), 1)
        self.assertEqual(len(calls), 1)

    def test_model_change_invalidates_cached_annotation(self):
        self.args.execute = True
        seen = []

        def fake(key, model, rubric, passage, limit):
            seen.append((model, passage["passage_id"]))
            return response()

        self.invoke(fake)
        self.args.model = "different-model"
        self.invoke(fake)
        self.assertEqual(seen[0][1], seen[2][1])
        self.assertNotEqual(seen[0][0], seen[2][0])


class TransportTests(unittest.TestCase):
    @patch("extract_style.requests.post")
    def test_structured_output_request(self, post):
        post.return_value.ok = True
        post.return_value.json.return_value = response()
        call_claude("secret", "test-model", "rubric", {"target": "hello"}, 1000)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(body["output_config"]["format"]["schema"], Annotation.model_json_schema())
        self.assertEqual(body["system"], "rubric")
        self.assertNotIn("secret", json.dumps(body))


if __name__ == "__main__":
    unittest.main()
