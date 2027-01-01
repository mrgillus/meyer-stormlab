import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import national_watch as nw  # noqa: E402

SPC = """Time,F_Scale,Location,County,State,Lat,Lon,Comments
2215,UNK,2 N Town,Lee,MS,34.1,-88.7,Homes destroyed. Two injuries reported. (MEG)
2230,UNK,Elsewhere,Pike,AL,32.0,-86.0,Trees down. (BMX)
Time,Speed,Location,County,State,Lat,Lon,Comments
2100,80,Ville,Cass,MO,38.6,-94.3,Measured gust. (EAX)
2105,UNK,Ville,Cass,MO,38.6,-94.3,Trees down. (EAX)
Time,Size,Location,County,State,Lat,Lon,Comments
2000,175,Hailtown,Dale,AL,31.3,-85.7,Golf ball to tennis ball. (TAE)
"""


class ParseTests(unittest.TestCase):
    def test_spc_three_tables(self):
        r = nw.parse_spc_reports(SPC)
        self.assertEqual({k: len(v) for k, v in r.items()}, {"tornado": 2, "wind": 2, "hail": 1})
        s = nw.summarize_spc(r, "today")
        self.assertEqual(s["by_state"]["tornado"], {"MS": 1, "AL": 1})
        self.assertEqual(len(s["tornado_remarks"]), 1)  # only the damage remark
        self.assertIn("injuries", s["casualty_remarks"][0])
        self.assertEqual(len(s["significant_wind_hail"]), 1)  # 80 kt gust; 1.75 in hail is below 2 in

    def test_empty_spc_file(self):
        r = nw.parse_spc_reports(SPC.split("\n")[0] + "\n")
        self.assertEqual(nw.summarize_spc(r, "today")["counts"], {"tornado": 0, "wind": 0, "hail": 0})

    def test_alerts_flag_emergency_and_states(self):
        feats = [
            {"properties": {"event": "Tornado Warning", "geocode": {"UGC": ["MSC081", "ALC093"]},
                            "parameters": {"tornadoDamageThreat": ["CATASTROPHIC"]},
                            "description": "...TORNADO EMERGENCY FOR TUPELO...", "headline": "h"}},
            {"properties": {"event": "Special Weather Statement", "geocode": {"UGC": ["MOC189"]}}},
        ]
        a = nw.summarize_alerts(feats)
        self.assertEqual(a["storm_based_warning_counts"]["Tornado Warning"]["by_state"], {"MS": 1, "AL": 1})
        self.assertNotIn("Special Weather Statement", a["area_alerts_states_covered"])
        self.assertIn("EMERGENCY", a["flagged"][0])

    def test_lsr_buckets(self):
        feats = [{"properties": {"typetext": "FOG", "state": "MO"}},
                 {"properties": {"typetext": "SNOW", "magnitude": "14.0", "unit": "INCH", "state": "MI",
                                 "city": "Gaylord", "remark": ""}},
                 {"properties": {"typetext": "FLASH FLOOD", "state": "TN", "city": "X", "remark": "Water rescue"}}]
        s = nw.summarize_lsr(feats)
        self.assertEqual(s["counts_by_type"]["SNOW"]["total"], 1)
        self.assertIn("14.0", s["top_snow_totals"][0])
        self.assertEqual(len(s["flood_reports"]), 1)
        self.assertNotIn("FOG", s["counts_by_type"])

    def test_watches_are_states_not_counts(self):
        f = lambda ugc: {"properties": {"event": "Tornado Watch", "geocode": {"UGC": ugc}}}
        a = nw.summarize_alerts([f(["MSC001"]), f(["MSC003", "ALC005"])])
        self.assertEqual(a["area_alerts_states_covered"]["Tornado Watch"], ["AL", "MS"])
        self.assertNotIn("Tornado Watch", a["storm_based_warning_counts"])

    def test_outlook_summary(self):
        t = ("...THERE IS A MODERATE RISK OF SEVERE THUNDERSTORMS ACROSS PARTS OF MS AND AL...\n\n"
             "...SUMMARY...\nA tornado outbreak is likely\nthis afternoon.\n\n...MS...\n")
        o = nw.outlook_summary(t)
        self.assertEqual(o["risk_lines"], ["MODERATE"])
        self.assertEqual(o["summary"], "A tornado outbreak is likely this afternoon.")

    def test_pre_block(self):
        html = "<html><body><pre class='x'>Short Range Discussion\n<b>Valid</b> 12Z &amp; later</pre></body></html>"
        self.assertEqual(nw.pre_block(html), "Short Range Discussion\nValid 12Z & later")
        self.assertIsNone(nw.pre_block("<p>none</p>"))

    def test_bsky_filters_reposts_old_and_others(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 7, 15, 0, tzinfo=dt.timezone.utc)
        def item(handle, text, ts, repost=False, rkey="abc"):
            it = {"post": {"uri": f"at://did:plc:x/app.bsky.feed.post/{rkey}", "author": {"handle": handle, "displayName": "Liz"},
                           "record": {"text": text, "createdAt": ts}}}
            if repost:
                it["reason"] = {"$type": "app.bsky.feed.defs#reasonRepost"}
            return it
        feed = {"feed": [item("wxliz.bsky.social", "Supercells  firing in MS", "2026-12-07T14:00:00Z"),
                         item("wxliz.bsky.social", "old news", "2026-12-05T14:00:00Z"),
                         item("other.bsky.social", "someone else", "2026-12-07T14:30:00Z", repost=True),
                         item("wxliz.bsky.social", "", "2026-12-07T14:10:00Z")]}
        posts = nw.bsky_posts(feed, "wxliz.bsky.social", now)
        self.assertEqual([p["text"] for p in posts], ["Supercells firing in MS"])
        self.assertEqual(posts[0]["url"], "https://bsky.app/profile/wxliz.bsky.social/post/abc")
        self.assertIn("CT", posts[0]["time_ct"])

    def test_weather_filter(self):
        self.assertTrue(nw.is_weather("Supercells firing in MS"))
        self.assertTrue(nw.is_weather("snow globe conditions this morning #cowx"))
        self.assertTrue(nw.is_weather("Tornado warning for Tupelo"))
        self.assertFalse(nw.is_weather("Just decorated our tree, with Christmas colors."))
        self.assertFalse(nw.is_weather("Great game last night!"))
        self.assertFalse(nw.is_weather("Front row seats, watch this"))

    def test_hash_ignores_build_time(self):
        a = {"built_at_ct": "x", "sources": {"a": 1}, "unavailable": []}
        b = {"built_at_ct": "y", "sources": {"a": 1}, "unavailable": []}
        self.assertEqual(nw.input_hash(a), nw.input_hash(b))

    def test_clean_drops_bad_states_and_caps(self):
        r = nw.clean({"situations": [{"states": ["ms", "Alabama", "AL"]}] * 9})
        self.assertEqual(len(r["situations"]), 6)
        self.assertEqual(r["situations"][0]["states"], ["MS", "AL"])

class HistoryTests(unittest.TestCase):
    def test_parse_vtec(self):
        v = nw.parse_vtec("/O.NEW.KREV.BZ.W.0003.270101T0600Z-270102T0000Z/")
        self.assertEqual((v["office"], v["phen"], v["sig"], v["etn"], v["begin_year"]), ("REV", "BZ", "W", 3, 2027))
        self.assertIsNone(nw.parse_vtec("/O.CON.KREV.BZ.W.0003.000000T0000Z-270102T0000Z/")["begin_year"])
        self.assertIsNone(nw.parse_vtec("nonsense"))

    def test_parse_max_etn_any_key(self):
        t = nw.parse_max_etn({"count": 2, "table": [
            {"wfo": "REV", "phenomena": "BZ", "significance": "W", "max_etn": 5},
            {"wfo": "KSTO", "phenomena": "BZ", "significance": "W", "max_etn": 2}]})
        self.assertEqual(t, {"REV.BZ.W": 5, "STO.BZ.W": 2})
        with self.assertRaises(ValueError):
            nw.parse_max_etn({"table": []})

    def test_parse_max_etn_columns_and_table(self):
        t = nw.parse_max_etn({"count": 2, "generated_at": "x",
                              "columns": [{"name": "wfo", "type": "str"}, {"name": "phenomena", "type": "str"},
                                          {"name": "significance", "type": "str"}, {"name": "max_etn", "type": "int"}],
                              "table": [["REV", "BZ", "W", 5], ["STO", "BZ", "W", 2]]})
        self.assertEqual(t, {"REV.BZ.W": 5, "STO.BZ.W": 2})
        t = nw.parse_max_etn({"columns": [{"name": "wfo"}], "table": [{"wfo": "REV", "phenomena": "BZ",
                                                                       "significance": "W", "max_etn": 3}]})
        self.assertEqual(t, {"REV.BZ.W": 3})
        t = nw.parse_max_etn({"columns": [], "table": [{"wfo": "REV", "phenomena": "BZ", "significance": "W",
                                                         "max_eventid": 7, "url": "/vtec/?year=2017"}]})
        self.assertEqual(t, {"REV.BZ.W": 7})

    def _feats(self):
        return [{"properties": {"event": "Blizzard Warning", "senderName": "NWS Reno NV",
                                "geocode": {"UGC": ["CAZ072", "NVZ002"]}, "sent": "2027-01-01T06:00:00Z",
                                "parameters": {"VTEC": ["/O.NEW.KREV.BZ.W.0002.270101T0600Z-270102T0000Z/"]}}},
                {"properties": {"event": "Blizzard Warning", "senderName": "NWS Reno NV",
                                "geocode": {"UGC": ["CAZ073"]}, "sent": "2027-01-01T07:00:00Z",
                                "parameters": {"VTEC": ["/O.CON.KREV.BZ.W.0019.000000T0000Z-270102T0000Z/"]}}},
                {"properties": {"event": "Tornado Watch", "parameters": {"VTEC": ["/O.NEW.KWNS.TO.A.0001.270101T0000Z-270101T0600Z/"]}}}]

    def test_warning_history_rows(self):
        import datetime as dt
        now = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
        fake = {y: {"REV.BZ.W": c} for y, c in zip(range(2017, 2027), [4, 0, 6, 3, 9, 2, 5, 4, 1, 7])}
        h = nw.warning_history(self._feats(), now, fetch=lambda y: fake[y])
        self.assertEqual(len(h["rows"]), 1)
        r = h["rows"][0]
        self.assertEqual((r["office_name"], r["fewest"], r["most"], r["median_per_year"], r["years_with_any"]),
                         ("NWS Reno NV", 0, 9, 4, 9))
        self.assertEqual(r["this_year_event_number"], {"2027": 2})
        self.assertEqual(r["states"], ["CA", "NV"])  # the CON of last year's #19 adds a zone, not a number
        self.assertEqual(r["years"], "2017-2026")

    def test_history_needs_half_the_years(self):
        import datetime as dt
        now = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
        def fetch(y):
            if y < 2023:
                raise RuntimeError("down")
            return {"REV.BZ.W": 1}
        h = nw.warning_history(self._feats(), now, fetch=fetch)
        self.assertEqual(h["rows"], [])
        self.assertEqual(len(h["unavailable"]), 6)

    def test_records_line_numbers_must_be_in_history(self):
        import datetime as dt
        now = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
        fake = {y: {"REV.BZ.W": c} for y, c in zip(range(2017, 2027), [4, 0, 6, 3, 9, 2, 5, 4, 1, 7])}
        rows = nw.warning_history(self._feats(), now, fetch=lambda y: fake[y])["rows"]
        ok = "NWS Reno issued a median of 4 blizzard warnings a year in 2017-2026 (0 to 9); this is its 2nd of 2027."
        bad = "NWS Reno issued a median of 12 blizzard warnings a year."
        r = nw.clean({"situations": [{"states": ["CA"], "norm_records": ok}, {"states": ["CA"], "norm_records": bad}]}, rows)
        self.assertEqual(r["situations"][0]["norm_records"], ok)
        self.assertEqual(r["situations"][1]["norm_records"], "")
        self.assertEqual(r["situations"][1]["norm_records_dropped"], bad)
        r = nw.clean({"situations": [{"states": ["CA"], "norm_records": ok}]}, None)
        self.assertEqual(r["situations"][0]["norm_records"], "")


if __name__ == "__main__":
    unittest.main()
