import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import daily_outlook as do  # noqa: E402

DAYS = ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"]


def block(snow=None, precip=None, gust=20.0, low=30.0, high=40.0, codes=None, days=DAYS):
    snow = snow or [0.0] * len(days)
    precip = precip or [0.0] * len(days)
    hours = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    return {
        "daily": {"time": days, "snowfall_sum": snow, "precipitation_sum": precip,
                  "wind_gusts_10m_max": [gust] * len(days), "temperature_2m_min": [low] * len(days),
                  "temperature_2m_max": [high] * len(days)},
        "hourly": {"time": hours, "snowfall": [0.0] * len(hours), "rain": [0.0] * len(hours),
                   "showers": [0.0] * len(hours), "weather_code": codes or [3] * len(hours)},
    }


def capture(at, heavy_models=(), heavy_day=1, drizzle_models=(), skip=()):
    """Heavy snow (3 in) on DAYS[heavy_day] for heavy_models; drizzle codes all of day 0 for drizzle_models."""
    town = {}
    for m in do.MODELS:
        if m in skip:
            continue
        snow = [0.0] * len(DAYS)
        if m in heavy_models:
            snow[heavy_day] = 3.0
        codes = [51 if (m in drizzle_models and i < 24) else 3 for i in range(24 * len(DAYS))]
        town[m] = block(snow=snow, codes=codes)
    return {"retrieved_at": at, "locations": {"St. Louis": dict(town), "Alton": dict(town)}, "short_range": {}}


class DailyOutlook(unittest.TestCase):
    def test_one_model_is_not_an_event(self):
        out, _ = do.build([capture("2026-12-25T16:00:00+00:00", heavy_models=["GFS"])], {}, {}, "2026-12-25")
        self.assertEqual(out["events"], [])
        self.assertTrue(all(r["event_id"] is None for r in out["days"]))

    def test_two_models_make_an_unnamed_event_on_first_day(self):
        out, reg = do.build([capture("2026-12-25T16:00:00+00:00", heavy_models=["GFS", "ECMWF"])],
                            {}, {}, "2026-12-25")
        self.assertEqual(len(out["events"]), 1)
        ev = out["events"][0]
        self.assertEqual((ev["start_date"], ev["hazards"], ev["name"]), ("2026-12-26", ["snow"], None))
        self.assertEqual(ev["label"], "Heavy snow")
        self.assertEqual(ev["streak_days"], 1)
        self.assertEqual(reg["events"], [])
        row = next(r for r in out["days"] if r["date"] == "2026-12-26")
        self.assertEqual(row["event_id"], ev["id"])

    def test_signals_are_conditions_not_events(self):
        out, _ = do.build([capture("2026-12-25T16:00:00+00:00", drizzle_models=["GFS", "ECMWF", "GEM", "ICON"])],
                          {}, {}, "2026-12-25")
        self.assertEqual(out["events"], [])
        row = out["days"][0]
        self.assertEqual(row["conditions"], [{"key": "drizzle", "label": "Drizzle",
                                              "models": ["GFS", "ECMWF", "GEM", "ICON"]}])

    def test_named_after_two_consecutive_days(self):
        two = ["GFS", "ECMWF"]
        caps = [capture("2026-12-24T16:00:00+00:00", heavy_models=two),
                capture("2026-12-25T16:00:00+00:00", heavy_models=two)]
        out, reg = do.build(caps, {"event_groups": [{"name": "Aster", "former_names": ["Avocet"]}]}, {}, "2026-12-25")
        ev = out["events"][0]
        self.assertEqual(ev["streak_days"], 2)
        self.assertEqual(ev["name"], "Bluebell")  # Aster taken by the catalog; next unused name
        self.assertEqual(reg["events"][0]["name"], "Bluebell")
        # The name sticks on later runs even though the registry is the only memory of it.
        out2, reg2 = do.build(caps + [capture("2026-12-25T22:00:00+00:00", heavy_models=two)],
                              {}, reg, "2026-12-25")
        self.assertEqual(out2["events"][0]["name"], "Bluebell")
        self.assertEqual(len(reg2["events"]), 1)

    def test_holding_across_midnight_is_not_two_days(self):
        two = ["GFS", "ECMWF"]
        # 7:38 PM CT Dec 25 and 12:02 AM CT Dec 26: two Central dates, but under 5 hours apart.
        caps = [capture("2026-12-26T01:38:00+00:00", heavy_models=two),
                capture("2026-12-26T06:02:00+00:00", heavy_models=two)]
        out, reg = do.build(caps, {}, {}, "2026-12-26")
        ev = out["events"][0]
        self.assertEqual(ev["streak_days"], 2)
        self.assertLess(ev["streak_hours"], 24)
        self.assertIsNone(ev["name"])
        self.assertEqual(reg["events"], [])

    def test_withdrawn_name_is_not_used_or_reused(self):
        two = ["GFS", "ECMWF"]
        reg = {"schema": 1, "events": [{"name": "Aster", "withdrawn": True, "start_date": "2026-12-26",
                                        "end_date": "2026-12-26", "hazards": ["snow"]}]}
        caps = [capture("2026-12-24T16:00:00+00:00", heavy_models=two),
                capture("2026-12-25T16:00:00+00:00", heavy_models=two)]
        out, reg2 = do.build(caps, {}, reg, "2026-12-25")
        self.assertEqual(out["events"][0]["name"], "Bluebell")
        self.assertEqual([r["name"] for r in reg2["events"]], ["Aster", "Bluebell"])

    def test_gap_day_breaks_the_streak(self):
        two = ["GFS", "ECMWF"]
        caps = [capture("2026-12-23T16:00:00+00:00", heavy_models=two),
                capture("2026-12-24T16:00:00+00:00", heavy_models=["GFS"]),
                capture("2026-12-25T16:00:00+00:00", heavy_models=two)]
        out, _ = do.build(caps, {}, {}, "2026-12-25")
        self.assertEqual(out["events"][0]["streak_days"], 1)
        self.assertIsNone(out["events"][0]["name"])

    def test_missing_models_do_not_count_as_crossing_or_dry(self):
        out, _ = do.build([capture("2026-12-25T16:00:00+00:00", heavy_models=["GFS"], skip=["GEM", "ICON"])],
                          {}, {}, "2026-12-25")
        self.assertEqual(out["events"], [])
        self.assertEqual(out["days"][0]["models_available"], ["GFS", "ECMWF"])

    def test_current_named_event_gets_hourly_clock(self):
        two = ["GFS", "ECMWF"]
        caps = [capture("2026-12-24T16:00:00+00:00", heavy_models=two, heavy_day=1),
                capture("2026-12-25T16:00:00+00:00", heavy_models=two, heavy_day=1)]
        out, _ = do.build(caps, {}, {}, "2026-12-26")
        ev = out["events"][0]
        self.assertTrue(ev["current"])
        self.assertIsNotNone(ev["dial"]["clock"])
        self.assertEqual(ev["dial"]["name"], ev["name"])

    def test_consecutive_event_days_merge(self):
        caps = [capture("2026-12-25T16:00:00+00:00", heavy_models=["GFS", "ECMWF"], heavy_day=1)]
        # Add a second heavy day for the same models.
        for town in caps[0]["locations"].values():
            for m in ("GFS", "ECMWF"):
                town[m]["daily"]["snowfall_sum"][2] = 2.5
        out, _ = do.build(caps, {}, {}, "2026-12-25")
        self.assertEqual(len(out["events"]), 1)
        self.assertEqual((out["events"][0]["start_date"], out["events"][0]["end_date"]), ("2026-12-26", "2026-12-27"))


if __name__ == "__main__":
    unittest.main()
