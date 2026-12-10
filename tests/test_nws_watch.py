import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nws_watch as W


class NwsWatchTests(unittest.TestCase):
    def test_save_is_add_only(self):
        with tempfile.TemporaryDirectory() as d:
            W.DATA = Path(d)
            self.assertTrue(W.save("a/b.json", {"x": 1}))
            self.assertFalse(W.save("a/b.json", {"x": 2}))
            self.assertIn('"x": 1', (Path(d) / "a/b.json").read_text())

    def test_recent(self):
        now = dt.datetime(2026, 12, 10, 12, tzinfo=dt.timezone.utc)
        self.assertTrue(W.recent("2026-12-10T10:30:00Z", now))
        self.assertFalse(W.recent("2026-12-10T08:00:00+00:00", now))
        self.assertFalse(W.recent(None, now))

    def test_notify_only_recent_and_only_with_topic(self):
        calls = []
        items = [dict(title="NWS: Winter Storm Watch", body="b", priority="high", tags="warning", click="u", push=True),
                 dict(title="old", body="b", priority="low", tags="memo", click="u", push=False)]
        self.assertEqual(W.notify(items, "", lambda *a: calls.append(a)), 0)
        self.assertEqual(W.notify(items, "topic", lambda *a: calls.append(a)), 1)
        self.assertEqual(calls[0][0], "https://ntfy.sh/topic")
        self.assertEqual(calls[0][2]["Priority"], "high")


if __name__ == "__main__":
    unittest.main()
