import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import event_analysis as ea  # noqa: E402


class DigestTests(unittest.TestCase):
    def test_hash_is_stable_and_order_independent(self):
        a = {"x": 1, "y": [1, 2]}
        b = {"y": [1, 2], "x": 1}
        self.assertEqual(ea.input_hash(a), ea.input_hash(b))

    def test_digest_from_repo_data(self):
        d = ea.build_digest()
        self.assertIn("groups", d)
        self.assertLessEqual(len(d["groups"]), ea.MAX_GROUPS)
        for k, r in d["ml_tested"].items():
            self.assertGreaterEqual(r["when_yes_happened"], 0)
            self.assertLessEqual(r["when_yes_happened"], 1)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.digest = {"forecast_captured_at": "2026-12-04T10:33:03+00:00", "ml_init": "20261204",
                       "groups": [{"group_id": "event-x", "name": "Iris", "weather": {"rain": {}}, "ml": {}}],
                       "ml_tested": {}}
        self.patches = [mock.patch.object(ea, "OUT", self.out),
                        mock.patch.object(ea, "build_digest", return_value=self.digest)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_no_key_skips_without_writing(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ea.main(), 0)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_unchanged_inputs_make_no_call(self):
        (self.out / "latest.json").write_text(json.dumps(
            {"input_sha256": ea.input_hash(self.digest), "prompt_version": ea.PROMPT_VERSION}))
        with mock.patch.object(ea, "call_claude") as call, mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}):
            self.assertEqual(ea.main(), 0)
            call.assert_not_called()

    def test_writes_archive_and_latest_and_clamps(self):
        result = {"events": [{"group_id": "event-x", "headline": "h", "current_picture": "c", "changes": "ch",
                              "alignment": "aligned", "alignment_text": "a", "trend": "steady",
                              "main_weather": "rain", "overall_chance_pct": 140, "chance_basis": "b",
                              "watch_next": "w"},
                             {"group_id": "not-in-digest", "overall_chance_pct": 5}]}
        usage = mock.Mock(input_tokens=10, output_tokens=5)
        with mock.patch.object(ea, "call_claude", return_value=(result, ea.MODEL, usage)), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}):
            self.assertEqual(ea.main(), 0)
        latest = json.loads((self.out / "latest.json").read_text())
        self.assertEqual([e["group_id"] for e in latest["events"]], ["event-x"])
        self.assertEqual(latest["events"][0]["overall_chance_pct"], 100)
        self.assertNotIn("digest", latest)
        archive = json.loads((self.out / latest["archive"]).read_text())
        self.assertEqual(archive["digest"], self.digest)
        self.assertIn("judgment", latest["chance_note"])


class RequestShapeTests(unittest.TestCase):
    def test_request_body(self):
        import anthropic
        import httpx2 as httpx
        seen = {}
        reply = {"id": "msg_1", "type": "message", "role": "assistant", "model": ea.MODEL,
                 "content": [{"type": "text", "text": json.dumps({"events": []})}],
                 "stop_reason": "end_turn", "stop_sequence": None,
                 "usage": {"input_tokens": 1, "output_tokens": 1}}

        def handler(request):
            seen["body"] = json.loads(request.content)
            seen["beta"] = request.headers.get("anthropic-beta")
            return httpx.Response(200, json=reply)

        real = anthropic.Anthropic
        client = real(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        with mock.patch.object(anthropic, "Anthropic", return_value=client):
            result, _, _ = ea.call_claude({"groups": []}, None)
        self.assertEqual(result, {"events": []})
        body = seen["body"]
        self.assertEqual(body["model"], "claude-opus-5-5")
        self.assertEqual(body["fallbacks"], "default")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("thinking", body)
        self.assertIn("server-side-fallback-2026-07-01", seen["beta"])


if __name__ == "__main__":
    unittest.main()
