"""Unit checks for local, source-traceable StormLab event intelligence."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from zoneinfo import ZoneInfo

from scripts import event_watch as watch


def snapshot(stamp, snow=3.2, date=None, models=("GFS", "ECMWF")):
    when = watch.parse_time(stamp).astimezone(watch.CT).date()
    day = date or (when + dt.timedelta(days=5)).isoformat()
    return {
        "retrieved_at": stamp, "errors": [],
        "locations": {
            "Wentzville": {
                name: {
                    "daily": {
                        "time": [day],
                        "snowfall_sum": [snow],
                        "precipitation_sum": [0.4],
                        "wind_gusts_10m_max": [20],
                        "temperature_2m_min": [34],
                        "temperature_2m_max": [45],
                    },
                    "hourly": {"time": [day + f"T{h:02d}:00" for h in range(24)],
                               "snowfall": [0.25] * 24, "temperature_2m": [30] * 24},
                    "hourly_units": {"snowfall": "inch", "temperature_2m": "°F"},
                    "units": {
                        "snowfall_sum": "inch",
                        "precipitation_sum": "inch",
                        "wind_gusts_10m_max": "mp/h",
                        "temperature_2m_min": "°F",
                        "temperature_2m_max": "°F",
                    },
                } for name in models
            }
        }
    }


class EventWatchTests(unittest.TestCase):
    def test_detects_regional_snow_signal_without_fake_probability(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        out = watch.captured_signals(snapshot(stamp))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kind"], "snow")
        self.assertEqual(out[0]["same_place_day_support"], 2)
        self.assertEqual(out[0]["models"], ["ECMWF", "GFS"])
        self.assertEqual(out[0]["wentzville"]["triggering_samples"], 2)
        self.assertNotIn("probability", out[0])

    def test_does_not_treat_missing_or_bad_units_as_zero_or_trigger(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=3.2)
        s["locations"]["Wentzville"]["GFS"]["units"]["snowfall_sum"] = "mystery"
        s["locations"]["Wentzville"]["ECMWF"]["daily"]["snowfall_sum"] = [None]
        self.assertEqual(watch.captured_signals(s), [])

    def test_warm_snow_and_trace_rain_do_not_trigger(self):
        s = snapshot(dt.datetime.now(watch.UTC).isoformat())
        for m in s["locations"]["Wentzville"].values():
            m["hourly"]["temperature_2m"] = [45] * 24
            m["daily"]["rain_sum"] = [.01]
            m["units"]["rain_sum"] = "inch"
        self.assertEqual(watch.captured_signals(s), [])

    def test_missing_hourly_snow_is_unknown(self):
        s = snapshot(dt.datetime.now(watch.UTC).isoformat())
        for m in s["locations"]["Wentzville"].values():
            del m["hourly"]
        self.assertEqual(watch.captured_signals(s), [])
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        self.assertEqual(watch.assess(s, "snow", day, day)["unknown_models"], 4)

    def test_conversion_and_cold_temperature(self):
        self.assertAlmostEqual(watch.normalized(2.54, "cm", "in"), 1)
        self.assertAlmostEqual(watch.normalized(0, "°C", "F"), 32)
        self.assertAlmostEqual(watch.normalized(48.28, "km/h", "mph"), 30, delta=.01)

    def test_idempotent_aggregation_and_persistent_tracking(self):
        with tempfile.TemporaryDirectory() as root:
            old_data, old_dest = watch.DATA, watch.DEST
            try:
                watch.DATA = pathlib.Path(root)
                watch.DEST = watch.DATA / "events"
                now = dt.datetime.now(watch.UTC)
                a = snapshot((now-dt.timedelta(hours=2)).isoformat(), snow=3.1)
                b = snapshot((now-dt.timedelta(hours=1)).isoformat(), snow=4.1)
                (watch.DATA / "history.json").write_text(
                    json.dumps([a,b]), encoding="utf-8")
                watch.main()
                catalog = json.loads((watch.DEST / "catalog.json").read_text())
                index = json.loads((watch.DEST / "index.json").read_text())
                self.assertEqual(len(catalog["events"]), 1)
                self.assertEqual(len(catalog["events"][0]["timeline"]), 2)
                self.assertEqual(len(index["events"]), 1)
                self.assertEqual(index["events"][0]["snapshots_seen"], 2)
                self.assertEqual(index["events"][0]["observation_status"], "not_connected")
                watch.main()
                catalog2 = json.loads((watch.DEST / "catalog.json").read_text())
                self.assertEqual(len(catalog2["events"][0]["timeline"]), 2)
                self.assertEqual(len(catalog2["processed_captures"]), 2)
            finally:
                watch.DATA, watch.DEST = old_data, old_dest

    def test_assessment_clear_missing_and_positive(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0, models=watch.MODELS)
        s["locations"] = {p: s["locations"]["Wentzville"].copy() for p in watch.PLACES}
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        self.assertEqual(watch.assess(s, "snow", day, day)["support_pct"], 0)
        del s["locations"]["Wentzville"]["ICON"]
        a = watch.assess(s, "snow", day, day)
        self.assertIsNone(a["support_pct"])
        self.assertEqual(a["possible_support_pct"], 25)
        s["locations"]["Wentzville"]["GFS"]["daily"]["snowfall_sum"] = [3]
        a = watch.assess(s, "snow", day, day)
        self.assertEqual(a["support_pct"], 25)
        self.assertEqual(a["possible_support_pct"], 50)

    def test_watch_name_and_faded_history_persist(self):
        now = dt.datetime.now(watch.UTC)
        a = snapshot((now-dt.timedelta(hours=3)).isoformat(), models=watch.MODELS)
        day = a["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        b = snapshot((now-dt.timedelta(hours=2)).isoformat(), snow=0, date=day, models=watch.MODELS)
        c = snapshot((now-dt.timedelta(hours=1)).isoformat(), date=day, models=watch.MODELS)
        for s in (a,b,c):
            s["locations"] = {p: s["locations"]["Wentzville"] for p in watch.PLACES}
        events = []
        watch.upsert(events, watch.captured_signals(a)[0], a["retrieved_at"], set())
        watch.assign_names(events)
        name = events[0]["name"]
        watch.update_assessments(events, [a,b])
        self.assertEqual([p["support_pct"] for p in events[0]["assessments"]], [100,0])
        watch.upsert(events, watch.captured_signals(c)[0], c["retrieved_at"], set())
        watch.assign_names(events)
        watch.update_assessments(events, [a,b,c])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["name"], name)
        self.assertEqual([p["support_pct"] for p in events[0]["assessments"]], [100,0,100])

    def test_expanded_hazards_and_missing_codes(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0)
        for m in s["locations"]["Wentzville"].values():
            m["daily"].update(rain_sum=[.35], showers_sum=[.32], weather_code=[95],
                              apparent_temperature_max=[106], apparent_temperature_min=[-2])
            m["units"].update(rain_sum="inch", showers_sum="inch", weather_code="wmo code",
                              apparent_temperature_max="°F", apparent_temperature_min="°F")
        kinds = {x["kind"] for x in watch.captured_signals(s)}
        self.assertEqual(kinds, {"rain", "showers", "thunderstorm", "heat_stress", "cold_stress"})
        self.assertEqual(watch.screen_value("ice", 66, "wmo code"), 1)
        self.assertEqual(watch.screen_value("ice", 61, "wmo code"), 0)
        self.assertIsNone(watch.screen_value("ice", None, "wmo code"))
        self.assertIsNone(watch.screen_value("ice", 66, "unknown"))
        self.assertIsNone(watch.screen_value("thunderstorm", 98, "wmo code"))

    def test_date_groups_preserve_mode_ids_and_parent_name(self):
        def mode(id, name, kind, start, end, status="in_latest_capture"):
            return dict(id=id, name=name, kind=kind, start_date=start, end_date=end,
                        first_seen="2026-11-24T12:00:00Z", last_seen="2026-11-25T12:00:00Z",
                        priority="notable", status=status)
        snow = mode("snow-1", "Dogwood", "snow", "2026-11-26", "2026-11-26")
        rain = mode("rain-1", "Alder", "precipitation", "2026-11-26", "2026-11-26")
        wind = mode("wind-1", "Gale", "wind", "2026-12-01", "2026-12-01")
        groups = watch.group_events([snow,rain,wind])
        self.assertEqual(len(groups), 2)
        group = groups[0]
        self.assertEqual(group["name"], watch.EVENT_NAMES[0])
        self.assertEqual(groups[1]["name"], watch.EVENT_NAMES[1])
        self.assertEqual(group["mode_ids"], ["rain-1","snow-1"])
        self.assertEqual(group["former_names"], [])
        rain["status"] = "not_in_latest_capture"
        updated = watch.group_events([snow,rain,wind], groups)
        self.assertEqual(updated[0]["id"], group["id"])
        self.assertEqual(updated[0]["status"], "in_latest_capture")
        rain["start_date"] = rain["end_date"] = "2026-11-28"
        split = watch.group_events([rain,wind,snow], updated)
        self.assertEqual(len(split), 3)
        self.assertEqual(split[0]["id"], group["id"])
        self.assertEqual(len({g["name"] for g in split}), 3)
        self.assertEqual(split[0]["name"], group["name"])

    def test_prior_capture_and_day_counts(self):
        caps = [{"retrieved_at": f"2026-12-0{d}T{h:02d}:00:00+00:00"} for d, h in ((1, 0), (1, 12), (1, 20), (2, 0))]
        self.assertEqual(watch.prior_capture(caps)["retrieved_at"], "2026-12-01T00:00:00+00:00")
        self.assertIsNone(watch.prior_capture(caps[-1:]))
        daily = {"points": [{"time": "2026-12-03", "supporting_models": 3}, {"time": "2026-12-04", "supporting_models": 1}]}
        prior = {"captured_at": "x", "points": [{"time": "2026-12-03", "supporting_models": 1, "unknown_models": 0}]}
        watch.add_prior(daily, prior)
        self.assertEqual(daily["points"][0]["prior_supporting_models"], 1)
        self.assertIsNone(daily["points"][1]["prior_supporting_models"])
        self.assertEqual(daily["prior_captured_at"], "x")

    def test_event_names_never_repeat_or_get_numbered(self):
        names = watch.EVENT_NAMES
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual([n[0] for n in names[:3]], ["A", "B", "C"])
        def mode(id, start):
            return dict(id=id, name=id, kind="snow", start_date=start, end_date=start,
                        first_seen="2026-11-24T12:00:00Z", last_seen="2026-11-25T12:00:00Z",
                        priority="notable", status="in_latest_capture")
        # A retired name (used by an event that has since aged out) is never handed out again.
        groups = watch.group_events([mode("a", "2026-12-01")], [], retired={names[0], names[1]})
        self.assertEqual(groups[0]["name"], names[2])
        # A legacy numbered repeat is replaced once; established names are kept.
        prev = [dict(id="event-a", name="Birch 2", primary_mode_id="a", mode_ids=["a"], first_seen="x"),
                dict(id="event-b", name="Cedar", primary_mode_id="b", mode_ids=["b"], first_seen="x")]
        out = watch.group_events([mode("a", "2026-12-01"), mode("b", "2026-12-05")], prev, retired={"Birch"})
        by = {g["id"]: g for g in out}
        self.assertEqual(by["event-b"]["name"], "Cedar")
        self.assertEqual(by["event-a"]["name"], names[0])
        self.assertEqual(by["event-a"]["former_names"], ["Birch 2"])
        # Past the list, names are unused two-word pairs, still never numbered.
        self.assertEqual(watch.next_event_name(set(names)), names[0] + " " + names[1])

    def test_daily_mode_support_does_not_spread_across_window(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0, models=watch.MODELS)
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        day2 = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
        for name, sample in s["locations"]["Wentzville"].items():
            sample["daily"]["time"] = [day, day2]
            sample["daily"]["snowfall_sum"] = [3 if name == "GFS" else 0, 0]
        s["locations"] = {p: s["locations"]["Wentzville"] for p in watch.PLACES}
        out = watch.daily_assessments(s, "snow", day, day2)
        self.assertEqual([p["support_pct"] for p in out], [25, 0])
        del s["locations"]["Wentzville"]["ICON"]
        out = watch.daily_assessments(s, "snow", day, day2)
        self.assertIsNone(out[1]["support_pct"])
        self.assertEqual(out[1]["possible_support_pct"], 25)

    def test_forecast_chart_quantities_include_nontriggering_values(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0, models=watch.MODELS)
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        for model, value in zip(watch.MODELS, [4, 2, 0, 0]):
            s["locations"]["Wentzville"][model]["daily"]["snowfall_sum"] = [value]
        s["locations"] = {p: s["locations"]["Wentzville"].copy() for p in watch.PLACES}
        point = watch.forecast_series(s, "snow", day, day)["points"][0]
        self.assertEqual(point["support_pct"], 50)
        self.assertEqual(point["quantity"], 1)
        del s["locations"]["Wentzville"]["ICON"]
        point = watch.forecast_series(s, "snow", day, day)["points"][0]
        self.assertEqual(point["unknown_models"], 1)
        self.assertEqual(point["quantity_models"], 3)
        self.assertEqual(point["quantity"], 2)

    def test_hourly_chart_uses_hourly_not_daily_threshold(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0, models=watch.MODELS)
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        for model in watch.MODELS:
            sample = s["locations"]["Wentzville"][model]
            sample["hourly"] = {"time": [day+"T12:00", day+"T13:00"],
                                "snowfall": [.1 if model == "GFS" else 0, 0]}
            sample["hourly_units"] = {"snowfall": "inch"}
        s["locations"] = {p: s["locations"]["Wentzville"].copy() for p in watch.PLACES}
        chart = watch.forecast_series(s, "snow", day, day, hourly=True)
        points = {p["time"]: p for p in chart["points"]}
        self.assertEqual(chart["threshold"], .01)
        self.assertEqual(points[day+"T12:00"]["support_pct"], 25)
        self.assertEqual(points[day+"T13:00"]["support_pct"], 0)
        self.assertIsNone(points[day+"T14:00"]["support_pct"])

    def test_routine_freeze_not_flagged_or_grouped(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0)
        for sample in s["locations"]["Wentzville"].values():
            sample["daily"]["temperature_2m_min"] = [25]
        self.assertEqual(watch.captured_signals(s), [])
        for sample in s["locations"]["Wentzville"].values():
            sample["daily"]["temperature_2m_min"] = [5]
        self.assertEqual({x["kind"] for x in watch.captured_signals(s)}, {"cold"})
        def mode(id, kind, start, end):
            return dict(id=id, name=id, kind=kind, start_date=start, end_date=end,
                        first_seen=stamp, last_seen=stamp, priority="notable",
                        status="in_latest_capture")
        snow = mode("snow", "snow", "2026-11-26", "2026-11-26")
        freeze = mode("freeze", "freeze", "2026-11-26", "2026-11-30")
        rain = mode("rain", "rain", "2026-11-29", "2026-11-29")
        groups = watch.group_events([snow, freeze, rain])
        self.assertEqual(len(groups), 1)                     # owner 2026-12-13: plain rain is not an event
        self.assertEqual(groups[0]["end_date"], "2026-11-26")
        self.assertEqual(groups[0]["mode_ids"], ["snow"])

    def test_temperature_anomalies_use_matching_daily_high_and_low(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        s = snapshot(stamp, snow=0, models=watch.MODELS)
        day = s["locations"]["Wentzville"]["GFS"]["daily"]["time"][0]
        s["climatology"] = {"period":"1991-2020","unit":"F",
            "places":{"Wentzville":{"station":"test"}},
            "stations":{"test":{"days":{day[5:]:{"high":45,"high_sd":8,"low":30,"low_sd":5}}}}}
        for sample in s["locations"]["Wentzville"].values():
            sample["daily"]["temperature_2m_max"]=[62]
            sample["daily"]["temperature_2m_min"]=[30]
        self.assertEqual({x["kind"] for x in watch.captured_signals(s)}, {"warm_day"})
        s["locations"] = {p: s["locations"]["Wentzville"].copy() for p in watch.PLACES}
        s["climatology"]["places"] = {p:{"station":"test"} for p in watch.PLACES}
        self.assertEqual(watch.assess(s,"warm_day",day,day)["support_pct"],100)
        self.assertEqual(watch.forecast_series(s,"warm_day",day,day)["points"][0]["quantity"],2.125)
        del s["climatology"]
        self.assertIsNone(watch.assess(s,"warm_day",day,day)["support_pct"])
        self.assertEqual(watch.captured_signals(s),[])

    def test_temporary_missing_model_does_not_claim_corroboration(self):
        stamp = dt.datetime.now(watch.UTC).isoformat()
        out = watch.captured_signals(snapshot(stamp, models=("GFS",)))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["same_place_day_support"], 1)


class ShortRangeTests(unittest.TestCase):
    def sample(self, day, rain, hours=24):
        return {"daily": {"time": [day], "rain_sum": [rain]}, "units": {"rain_sum": "inch"},
                "hourly": {"time": [day + f"T{h:02d}:00" for h in range(24)],
                           "temperature_2m": [40] * hours + [None] * (24 - hours)}}

    def snap(self, day, hrrr, rrfs, rrfs_hours=24):
        s = {"retrieved_at": "2026-12-03T12:00:00+00:00", "locations": {}, "short_range": {}}
        for place in watch.PLACES:
            s["locations"][place] = {m: self.sample(day, 0.0) for m in watch.MODELS}
            s["short_range"][place] = {"HRRR": self.sample(day, hrrr), "RRFS": self.sample(day, rrfs, rrfs_hours)}
        return s

    def group(self, day):
        return {"start_date": day, "end_date": day}, [{"kind": "rain", "start_date": day, "end_date": day}]

    def test_short_range_kept_out_of_the_four_model_count(self):
        day = "2026-12-04"
        g, modes = self.group(day)
        p = watch.group_forecast(self.snap(day, 0.5, 0.0), g, modes)["rain"]["daily"]["points"][0]
        self.assertEqual(p["supporting_models"], 0)
        self.assertEqual(set(p["models"]), set(watch.MODELS))
        self.assertEqual(p["short_range"]["models"], {"HRRR": "supports", "RRFS": "clear"})
        self.assertEqual((p["short_range"]["supporting"], p["short_range"]["total"]), (1, 2))

    def test_partial_day_is_unknown_unless_it_already_hits(self):
        day = "2026-12-04"
        g, modes = self.group(day)
        p = watch.group_forecast(self.snap(day, 0.5, 0.0, rrfs_hours=10), g, modes)["rain"]["daily"]["points"][0]
        self.assertEqual(p["short_range"]["models"]["RRFS"], "unknown")
        p = watch.group_forecast(self.snap(day, 0.0, 0.4, rrfs_hours=10), g, modes)["rain"]["daily"]["points"][0]
        self.assertEqual(p["short_range"]["models"]["RRFS"], "supports")

    def test_no_short_range_data_adds_nothing(self):
        day = "2026-12-04"
        g, modes = self.group(day)
        s = self.snap(day, 0.5, 0.5)
        del s["short_range"]
        p = watch.group_forecast(s, g, modes)["rain"]["daily"]["points"][0]
        self.assertNotIn("short_range", p)


if __name__ == "__main__":
    unittest.main()


class Next24Tests(unittest.TestCase):
    def snap(self):
        # capture 2026-12-03 18:00 UTC = 12:00 CST; two days of hourly data, rain only at 15:00 CST on Dec 3
        s = {"retrieved_at": "2026-12-03T18:00:00+00:00", "locations": {}, "short_range": {}}
        times = [f"2026-12-0{d}T{h:02d}:00" for d in (3, 4) for h in range(24)]
        rain = [0.2 if t == "2026-12-03T15:00" else 0.0 for t in times]
        sample = {"daily": {"time": ["2026-12-03", "2026-12-04"], "rain_sum": [0.2, 0.0]}, "units": {"rain_sum": "inch"},
                  "hourly": {"time": times, "rain": rain, "temperature_2m": [40] * 48}, "hourly_units": {"rain": "inch"}}
        for place in watch.PLACES:
            s["locations"][place] = {m: sample for m in watch.MODELS}
            s["short_range"][place] = {m: sample for m in watch.SHORT_MODELS}
        return s

    def test_window_is_next_24_hours_central(self):
        nxt = watch.next24(self.snap(), "rain", {"start_date": "2026-12-03", "end_date": "2026-12-05"})
        times = [p["time"] for p in nxt["points"]]
        self.assertEqual((times[0], times[-1], len(times)), ("2026-12-03T12:00", "2026-12-04T11:00", 24))
        hit = next(p for p in nxt["points"] if p["time"] == "2026-12-03T15:00")
        self.assertEqual(hit["supporting_models"], 4)
        self.assertEqual(hit["short_range"]["supporting"], 2)                  # separate, not in the n/4 count

    def test_only_while_event_covers_today_and_not_for_anomaly_kinds(self):
        self.assertIsNone(watch.next24(self.snap(), "rain", {"start_date": "2026-12-05", "end_date": "2026-12-07"}))
        self.assertIsNone(watch.next24(self.snap(), "warm_night", {"start_date": "2026-12-03", "end_date": "2026-12-05"}))


class GroupSpanAndNameTests(unittest.TestCase):
    def mode(self, mid, start, end, seen="2026-11-25T00:00:00+00:00"):
        return {"id": mid, "kind": "snow", "start_date": start, "end_date": end, "first_seen": seen,
                "last_seen": seen, "status": "in_latest_capture", "priority": "routine"}

    def test_drizzle_alone_makes_no_event(self):
        drizzle = dict(self.mode("dz", "2026-12-10", "2026-12-12"), kind="drizzle")
        self.assertEqual(watch.group_events([drizzle]), [])
        gs = watch.group_events([drizzle, self.mode("r", "2026-12-12", "2026-12-13")])
        self.assertEqual([g["start_date"] for g in gs], ["2026-12-12"])

    def test_routine_weather_never_forms_links_or_stretches(self):
        # Owner 2026-12-13: rain, showers, drizzle, fog, flurries and seasonal-temperature signals never make,
        # link or stretch an event; they still ride along inside the event they touch.
        routine = [dict(self.mode(k, "2026-12-03", "2026-12-08"), kind=k) for k in
                   ("rain", "showers", "drizzle", "fog", "light_snow", "warm_night", "cold_day")]
        self.assertEqual(watch.group_events(routine), [])
        fri = self.mode("fri", "2026-12-04", "2026-12-04")
        sun = self.mode("sun", "2026-12-06", "2026-12-06")
        gs = watch.group_events([fri, sun] + routine)
        self.assertEqual([(g["start_date"], g["end_date"]) for g in gs],
                         [("2026-12-04", "2026-12-04"), ("2026-12-06", "2026-12-06")])
        self.assertIn("rain", gs[0]["mode_ids"])

    def test_chained_overlaps_split_at_max_span(self):
        ms = [self.mode("a", "2026-12-03", "2026-12-04"), self.mode("b", "2026-12-04", "2026-12-06"),
              self.mode("c", "2026-12-06", "2026-12-09"), self.mode("d", "2026-12-09", "2026-12-12")]
        gs = watch.group_events(ms)
        self.assertTrue(all(watch.span_days(g["start_date"], g["end_date"]) <= watch.MAX_GROUP_DAYS for g in gs))
        self.assertGreater(len(gs), 1)

    def test_name_follows_most_shared_modes_not_oldest(self):
        prev = [{"id": "event-old", "name": "Aster", "primary_mode_id": "x", "mode_ids": ["x"], "former_names": [],
                 "first_seen": "2026-11-20T00:00:00+00:00"},
                {"id": "event-cur", "name": "Iris", "primary_mode_id": "a", "mode_ids": ["a", "b"], "former_names": [],
                 "first_seen": "2026-11-25T00:00:00+00:00"}]
        ms = [self.mode("x", "2026-12-03", "2026-12-03", "2026-11-20T00:00:00+00:00"),
              self.mode("a", "2026-12-03", "2026-12-04"), self.mode("b", "2026-12-04", "2026-12-04")]
        gs = watch.group_events(ms, prev, {"Aster", "Iris"})
        self.assertEqual([g["name"] for g in gs], ["Iris"])


class OwnerRenameTests(unittest.TestCase):
    def test_restores_own_former_name(self):
        seen = "2026-11-25T00:00:00+00:00"
        m = {"id": "a", "kind": "snow", "start_date": "2026-12-04", "end_date": "2026-12-05", "first_seen": seen,
             "last_seen": seen, "status": "in_latest_capture", "priority": "routine"}
        gid = next(iter(watch.OWNER_RENAMES))
        prev = [{"id": gid, "name": "Cedar", "primary_mode_id": "a", "mode_ids": ["a"],
                 "former_names": [watch.OWNER_RENAMES[gid]], "first_seen": seen}]
        g, = watch.group_events([m], prev, {"Cedar", watch.OWNER_RENAMES[gid]})
        self.assertEqual(g["name"], watch.OWNER_RENAMES[gid])
        self.assertIn("Cedar", g["former_names"])
        self.assertNotIn(g["name"], g["former_names"])


class WetLadderTests(unittest.TestCase):
    def pts(self, **kinds):
        return {k: {"models": dict(zip(watch.MODELS, v))} for k, v in kinds.items()}

    def test_one_level_per_model_and_half_rule(self):
        S, C = "supports", "clear"
        # GFS drizzle+rain -> rain; ECMWF rain; GEM storms; ICON nothing. 3 wet, need 2: rain (3 reach it).
        p = watch.wet_point("2026-12-05", self.pts(drizzle=[S, C, C, C], rain=[S, S, C, C],
                                                   thunderstorm=[C, C, S, C]), watch.MODELS)
        self.assertEqual(p["level"], "rain")
        self.assertEqual(p["supporting_models"], 3)
        self.assertEqual(p["model_levels"]["GFS"], "rain")
        self.assertEqual(p["model_levels"]["GEM"], "thunderstorm")

    def test_storms_called_when_half_agree(self):
        S, C = "supports", "clear"
        p = watch.wet_point("t", self.pts(rain=[S, S, S, S], thunderstorm=[S, S, C, C]), watch.MODELS)
        self.assertEqual((p["level"], p["supporting_models"]), ("thunderstorm", 2))

    def test_drizzle_only_and_dry(self):
        S, C = "supports", "clear"
        p = watch.wet_point("t", self.pts(drizzle=[S, C, C, C], rain=[C, C, C, C]), watch.MODELS)
        self.assertEqual((p["level"], p["supporting_models"]), ("drizzle", 1))
        d = watch.wet_point("t", self.pts(drizzle=[C] * 4, rain=[C] * 4), watch.MODELS)
        self.assertEqual((d["level"], d["supporting_models"]), (None, 0))


class StableGroupTests(unittest.TestCase):
    """Owner 2026-12-11: storm names and time frames must hold between forecast updates."""
    today = dt.date(2026, 12, 9)

    def mode(self, mid, start, end, kind="snow"):
        seen = "2026-12-10T00:00:00+00:00"
        return {"id": mid, "kind": kind, "start_date": start, "end_date": end, "first_seen": seen,
                "last_seen": seen, "status": "in_latest_capture", "priority": "routine"}

    def group(self, gid, name, ids, start, end):
        return {"id": gid, "name": name, "primary_mode_id": ids[0], "mode_ids": ids, "former_names": [],
                "start_date": start, "end_date": end, "first_seen": "2026-12-10T00:00:00+00:00"}

    def test_named_groups_never_merge_and_new_mode_joins_one(self):
        prev = [self.group("g1", "Oriole", ["a"], "2026-12-12", "2026-12-13"),
                self.group("g2", "Avocet", ["b"], "2026-12-14", "2026-12-15")]
        ms = [self.mode("a", "2026-12-12", "2026-12-13"), self.mode("b", "2026-12-14", "2026-12-15"),
              self.mode("bridge", "2026-12-13", "2026-12-13")]      # would chain both into one group before
        gs, held = watch.stabilize_groups(ms, prev, {"Oriole", "Avocet"}, self.today)
        self.assertEqual([g["name"] for g in gs], ["Oriole", "Avocet"])
        self.assertEqual(sum("bridge" in g["mode_ids"] for g in gs), 1)
        self.assertEqual(held, [])

    def test_far_new_group_waits_for_second_capture_near_one_does_not(self):
        prev = [self.group("g1", "Oriole", ["a"], "2026-12-12", "2026-12-13")]
        base = [self.mode("a", "2026-12-12", "2026-12-13")]
        far = self.mode("far", "2026-12-20", "2026-12-20")
        gs, held = watch.stabilize_groups(base + [far], prev, {"Oriole"}, self.today)
        self.assertEqual([g["name"] for g in gs], ["Oriole"])
        self.assertEqual(held[0]["mode_ids"], ["far"])
        gs, held = watch.stabilize_groups(base + [far], gs, {"Oriole"}, self.today, held)
        self.assertEqual(len(gs), 2)
        self.assertEqual(held, [])
        near = self.mode("near", "2026-12-11", "2026-12-11")      # starts within 3 days: shown at once
        gs, _ = watch.stabilize_groups(base + [near], prev, {"Oriole"}, self.today)
        self.assertEqual(len(gs), 2)

    def test_dates_change_only_after_two_captures_agree(self):
        prev = [self.group("g1", "Avocet", ["a"], "2026-12-13", "2026-12-14")]
        moved = [self.mode("a", "2026-12-14", "2026-12-15")]
        gs, _ = watch.stabilize_groups(moved, prev, {"Avocet"}, self.today)
        self.assertEqual((gs[0]["start_date"], gs[0]["end_date"]), ("2026-12-13", "2026-12-14"))
        back = watch.stabilize_groups([self.mode("a", "2026-12-13", "2026-12-14")], gs, {"Avocet"}, self.today)[0]
        self.assertNotIn("pending_window", back[0])                 # a one-run wobble never shows
        gs, _ = watch.stabilize_groups(moved, gs, {"Avocet"}, self.today)
        self.assertEqual((gs[0]["start_date"], gs[0]["end_date"]), ("2026-12-14", "2026-12-15"))
        self.assertEqual(gs[0]["name"], "Avocet")

    def test_whole_group_moving_keeps_its_name_and_days_never_overlap(self):
        prev = [self.group("g1", "Grosbeak", ["a"], "2026-12-15", "2026-12-16"),
                self.group("g2", "Elm", ["b"], "2026-12-18", "2026-12-18")]
        ms = [self.mode("a", "2026-12-20", "2026-12-21"), self.mode("b", "2026-12-16", "2026-12-18")]
        gs, _ = watch.stabilize_groups(ms, prev, {"Grosbeak", "Elm"}, self.today)
        gs, _ = watch.stabilize_groups(ms, gs, {"Grosbeak", "Elm"}, self.today)
        self.assertEqual({g["name"] for g in gs}, {"Grosbeak", "Elm"})
        days = [(g["start_date"], g["end_date"]) for g in gs]
        self.assertTrue(all(a[1] < b[0] for a, b in zip(days, days[1:])), days)

    def test_rerun_on_same_capture_is_not_a_second_sighting(self):
        prev = [self.group("g1", "Avocet", ["a"], "2026-12-13", "2026-12-14")]
        moved = [self.mode("a", "2026-12-14", "2026-12-15")]
        gs, _ = watch.stabilize_groups(moved, prev, {"Avocet"}, self.today, (), "cap1")
        gs, _ = watch.stabilize_groups(moved, gs, {"Avocet"}, self.today, (), "cap1")     # same capture again
        self.assertEqual((gs[0]["start_date"], gs[0]["end_date"]), ("2026-12-13", "2026-12-14"))
        gs, _ = watch.stabilize_groups(moved, gs, {"Avocet"}, self.today, (), "cap2")
        self.assertEqual((gs[0]["start_date"], gs[0]["end_date"]), ("2026-12-14", "2026-12-15"))
        far = self.mode("far", "2026-12-20", "2026-12-20")
        _, held = watch.stabilize_groups(moved + [far], gs, {"Avocet"}, self.today, (), "cap2")
        gs2, held = watch.stabilize_groups(moved + [far], gs, {"Avocet"}, self.today, held, "cap2")
        self.assertEqual(len(gs2), 1)                                    # still held after a same-capture rerun
        gs3, _ = watch.stabilize_groups(moved + [far], gs, {"Avocet"}, self.today, held, "cap3")
        self.assertEqual(len(gs3), 2)

    def test_group_inside_another_trims_the_earlier_group(self):
        prev = [self.group("g1", "Elm", ["a"], "2026-12-21", "2026-12-22"),
                self.group("g2", "Lark", ["b"], "2026-12-22", "2026-12-22")]
        ms = [self.mode("a", "2026-12-21", "2026-12-22"), self.mode("b", "2026-12-22", "2026-12-22")]
        gs, _ = watch.stabilize_groups(ms, prev, {"Elm", "Lark"}, self.today, (), "c")
        self.assertEqual([(g["name"], g["start_date"], g["end_date"]) for g in gs],
                         [("Elm", "2026-12-21", "2026-12-21"), ("Lark", "2026-12-22", "2026-12-22")])

    def test_same_day_events_merge_under_the_oldest_name(self):
        # Owner 2026-12-18 ("need to dedup"): Osprey, Elm and Lark all sat on Dec 23 as separate events.
        prev = [self.group("g-ice", "Osprey", ["ice"], "2026-12-23", "2026-12-23"),
                self.group("g-snow", "Elm", ["snow2"], "2026-12-23", "2026-12-23"),
                self.group("g-wind", "Lark", ["wind"], "2026-12-23", "2026-12-23")]
        prev[2]["first_seen"] = "2026-12-06T00:00:00+00:00"        # Lark is the oldest
        ms = [self.mode("ice", "2026-12-23", "2026-12-23", "ice"),
              self.mode("snow2", "2026-12-23", "2026-12-23"),
              self.mode("wind", "2026-12-23", "2026-12-23", "wind")]
        ms[2]["first_seen"] = "2026-12-06T00:00:00+00:00"
        gs, _ = watch.stabilize_groups(ms, prev, {"Osprey", "Elm", "Lark"}, self.today, (), "c")
        self.assertEqual(len(gs), 1)
        g = gs[0]
        self.assertEqual((g["id"], g["name"]), ("g-wind", "Lark"))
        self.assertEqual(g["former_names"], ["Elm", "Osprey"])
        self.assertEqual(set(g["mode_ids"]), {"ice", "snow2", "wind"})
        self.assertEqual((g["start_date"], g["end_date"]), ("2026-12-23", "2026-12-23"))
        again, _ = watch.stabilize_groups(ms, gs, {"Osprey", "Elm", "Lark"}, self.today, (), "c2")
        self.assertEqual([(x["name"], x["former_names"]) for x in again], [("Lark", ["Elm", "Osprey"])])

    def test_merge_never_fires_when_trimming_separates_them(self):
        prev = [self.group("g1", "Elm", ["a"], "2026-12-21", "2026-12-22"),
                self.group("g2", "Lark", ["b"], "2026-12-22", "2026-12-23")]
        ms = [self.mode("a", "2026-12-21", "2026-12-22"), self.mode("b", "2026-12-22", "2026-12-23")]
        gs, _ = watch.stabilize_groups(ms, prev, {"Elm", "Lark"}, self.today, (), "c")
        self.assertEqual([g["name"] for g in gs], ["Elm", "Lark"])

    def test_no_event_spans_more_than_two_days(self):
        prev = [self.group("g1", "Avocet", ["a", "b"], "2026-12-12", "2026-12-17")]
        ms = [self.mode("a", "2026-12-14", "2026-12-14"), self.mode("b", "2026-12-17", "2026-12-17"),
              self.mode("long", "2026-12-14", "2026-12-18")]
        for cap in ("c1", "c2"):
            prev, _ = watch.stabilize_groups(ms, prev, {"Avocet"}, self.today, (), cap)
        self.assertTrue(all(watch.span_days(g["start_date"], g["end_date"]) <= 2 for g in prev), prev)
        self.assertEqual(prev[0]["name"], "Avocet")

    def test_routine_only_group_is_dropped_and_name_not_reused(self):
        prev = [self.group("g1", "Kingfisher", ["r"], "2026-12-10", "2026-12-10")]
        ms = [self.mode("r", "2026-12-10", "2026-12-10", kind="rain"), self.mode("s", "2026-12-10", "2026-12-10")]
        gs, _ = watch.stabilize_groups(ms, prev, {"Kingfisher"}, self.today)
        self.assertEqual(len(gs), 1)
        self.assertNotEqual(gs[0]["name"], "Kingfisher")
        self.assertIn("r", gs[0]["mode_ids"])                    # the rain rides along, it just can't lead

    def test_close_in_dates_only_shrink(self):
        prev = [self.group("g1", "Avocet", ["a"], "2026-12-10", "2026-12-11")]   # starts tomorrow
        for cap in ("c1", "c2"):
            prev, _ = watch.stabilize_groups([self.mode("a", "2026-12-11", "2026-12-12")], prev,
                                             {"Avocet"}, self.today, (), cap)
        self.assertEqual((prev[0]["start_date"], prev[0]["end_date"]), ("2026-12-11", "2026-12-11"))
        for cap in ("c3", "c4"):
            prev, _ = watch.stabilize_groups([self.mode("a", "2026-12-10", "2026-12-11")], prev,
                                             {"Avocet"}, self.today, (), cap)
        self.assertEqual((prev[0]["start_date"], prev[0]["end_date"]), ("2026-12-11", "2026-12-11"))
