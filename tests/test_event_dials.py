import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import event_dials as ed  # noqa: E402


def block(days, snow, precip, gust=20.0, low=30.0, high=40.0, codes=None):
    hours = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    codes = codes or [3] * len(hours)
    return {
        "daily": {"time": days, "snowfall_sum": snow, "precipitation_sum": precip,
                  "wind_gusts_10m_max": [gust] * len(days), "temperature_2m_min": [low] * len(days),
                  "temperature_2m_max": [high] * len(days)},
        "hourly": {"time": hours, "snowfall": [0.1] * len(hours), "rain": [0.0] * len(hours),
                   "showers": [0.0] * len(hours), "weather_code": codes},
    }


DAYS = ["2026-12-16", "2026-12-17"]


def capture(at, gfs_a, gfs_b, ecmwf=True):
    towns = {
        "St. Louis": {"GFS": gfs_a, **({"ECMWF": block(DAYS, [1, 1], [0.1, 0.1])} if ecmwf else {})},
        "Alton": {"GFS": gfs_b, **({"ECMWF": block(DAYS, [0, 0], [0, 0])} if ecmwf else {})},
    }
    return {"retrieved_at": at, "locations": towns, "short_range": {}}


class DialTests(unittest.TestCase):
    def setUp(self):
        self.index = {"event_groups": [{"id": "g1", "name": "Mallard", "start_date": DAYS[0], "end_date": DAYS[1],
                                        "status": "in_latest_capture", "mode_ids": ["snow-20261217", "ice-20261217"]}]}

    def test_worst_town_and_window_sums(self):
        ice = [3] * 24 + [66] * 4 + [3] * 20
        a = block(DAYS, [1.0, 2.0], [0.2, 0.3], gust=30, low=12, codes=ice)
        b = block(DAYS, [0.5, 0.5], [0.4, 0.4], gust=41, low=20)
        out = ed.build([capture("2026-12-14T10:00:00+00:00", a, b)], self.index, "2026-12-14")
        m = out["events"][0]["runs"][0]["models"]["GFS"]
        self.assertEqual(m["snow_in"], 3.0)       # St. Louis 1+2 beats Alton 0.5+0.5
        self.assertEqual(m["precip_in"], 0.8)     # Alton 0.4+0.4 beats St. Louis 0.5
        self.assertEqual(m["gust_mph"], 41)
        self.assertEqual(m["low_f"], 12)
        self.assertEqual(m["ice_hours"], 4)
        self.assertEqual(out["events"][0]["kinds"], ["ice", "snow"])

    def test_model_that_does_not_reach_window_is_none_not_zero(self):
        short = block(DAYS[:1], [0.0], [0.0])
        out = ed.build([capture("2026-12-14T10:00:00+00:00", short, short)], self.index, "2026-12-14")
        run = out["events"][0]["runs"][0]["models"]
        self.assertIsNone(run["GFS"])
        self.assertIsNotNone(run["ECMWF"])

    def test_runs_oldest_first_and_capped(self):
        caps = [capture(f"2026-12-{10 + i // 4:02d}T{(i % 4) * 6:02d}:00:00+00:00",
                        block(DAYS, [i, 0], [0, 0]), block(DAYS, [0, 0], [0, 0])) for i in range(15)]
        out = ed.build(list(reversed(caps)), self.index, "2026-12-14")
        runs = out["events"][0]["runs"]
        self.assertEqual(len(runs), ed.MAX_RUNS)
        self.assertEqual([r["models"]["GFS"]["snow_in"] for r in runs], list(range(3, 15)))

    def test_clock_only_when_event_is_today_or_tomorrow(self):
        c = capture("2026-12-14T10:00:00+00:00", block(DAYS, [1, 1], [0, 0]), block(DAYS, [0, 0], [0, 0]))
        far = ed.build([c], self.index, "2026-12-13")
        self.assertIsNone(far["events"][0]["clock"])
        near = ed.build([c], self.index, "2026-12-15")
        clock = near["events"][0]["clock"]
        self.assertEqual(len(clock["models"]["GFS"]), 48)
        self.assertEqual(clock["models"]["GFS"][0], [0.1, 0.0, 3])
        self.assertIsNone(clock["models"]["HRRR"])

    def test_passed_and_far_events_skipped(self):
        idx = {"event_groups": [
            {"id": "old", "start_date": "2026-12-10", "end_date": "2026-12-10", "status": "in_latest_capture"},
            {"id": "gone", "start_date": DAYS[0], "end_date": DAYS[1], "status": "forecast_window_passed"},
            {"id": "far", "start_date": "2026-12-30", "end_date": "2026-12-30", "status": "in_latest_capture"}]}
        c = capture("2026-12-14T10:00:00+00:00", block(DAYS, [1, 1], [0, 0]), block(DAYS, [0, 0], [0, 0]))
        self.assertEqual(ed.build([c], idx, "2026-12-14")["events"], [])


if __name__ == "__main__":
    unittest.main()
