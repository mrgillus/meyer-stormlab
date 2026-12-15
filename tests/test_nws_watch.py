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


    def test_pns_and_lsr_archived_never_pushed(self):
        import json
        now = dt.datetime(2026, 12, 15, 14, tzinfo=dt.timezone.utc)

        def fake_get(url, accept=None):
            if "/products/types/" in url:
                code = url.split("/types/")[1].split("/")[0]
                return json.dumps({"@graph": [{"id": f"{code}-{i}", "issuanceTime": "2026-12-15T13:30:00Z"}
                                              for i in range(12)]})
            pid = url.rsplit("/", 1)[1]
            return json.dumps({"issuanceTime": "2026-12-15T13:30:00Z",
                               "productText": "\n" * 9 + "Snowfall reports from the storm on Monday, several inches"})
        with tempfile.TemporaryDirectory() as d:
            W.DATA, old = Path(d), W.get
            W.get = fake_get
            try:
                out = W.products(now)
            finally:
                W.get = old
            self.assertEqual(len(list(Path(d, "products/PNS").glob("*.json"))), W.ARCHIVE_ONLY_DEPTH)
            self.assertEqual(len(list(Path(d, "products/LSR").glob("*.json"))), W.ARCHIVE_ONLY_DEPTH)
            self.assertEqual(len(list(Path(d, "products/WSW").glob("*.json"))), 3)
            self.assertFalse([o for o in out if "Public information" in o["title"] or "Local storm" in o["title"]])
            self.assertTrue([o for o in out if "Winter weather" in o["title"]])

if __name__ == "__main__":
    unittest.main()
