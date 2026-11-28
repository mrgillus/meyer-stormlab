import datetime as dt
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import notify_update as N

TODAY = dt.date(2026, 11, 28)


def index(capture, pct, status="in_latest_capture"):
    return {"source_latest_capture": capture,
            "events": [{"id": "rain-1", "kind": "rain", "status": status,
                        "assessments": [{"support_pct": pct}]}],
            "event_groups": [{"name": "Birch", "start_date": "2026-11-29", "end_date": "2026-11-29",
                              "status": status, "mode_ids": ["rain-1"]}]}


class EventsMessage(unittest.TestCase):
    def test_same_capture_is_silent(self):
        a = index("2026-11-28T22:19:00+00:00", 100)
        self.assertIsNone(N.events_message(a, a, TODAY))

    def test_new_capture_lists_event_and_big_change(self):
        m = N.events_message(index("2026-11-28T22:19:00+00:00", 100), index("2026-11-28T16:24:00+00:00", 50), TODAY)
        self.assertIn("Birch · tomorrow · Rain 100% (was 50%)", m["body"])
        self.assertIn("not a probability", m["body"])

    def test_faded_events_omitted(self):
        m = N.events_message(index("2026-11-28T22:19:00+00:00", 0, "not_in_latest_capture"), None, TODAY)
        self.assertIn("No weather events tracked", m["body"])


class MlMessage(unittest.TestCase):
    def status(self, init):
        return {"windows": [{"initialization_utc": init, "lead_hours": 24, "status": "research_only",
                             "mappings": [{"points": [{"rf_inches": 0.003}, {"rf_inches": 1.26}]}]}]}

    def test_rerun_of_same_init_is_silent(self):
        self.assertIsNone(N.ml_message(self.status("20261128T00Z"), self.status("20261128T00Z")))

    def test_new_init_notifies(self):
        m = N.ml_message(self.status("20261128T00Z"), self.status("20261127T00Z"))
        self.assertIn("GEFS 00Z Nov 28", m["body"])
        self.assertIn('+24h: up to 1.3" snow across 2 stations', m["body"])


if __name__ == "__main__":
    unittest.main()
