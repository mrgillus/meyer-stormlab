import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gefs_stations_ops as O  # noqa: E402
import gefs_stations as S  # noqa: E402
import gefs_station_profiles as P  # noqa: E402

PTS = [(38.6, -90.2), (39.0, -91.0)]


def fake_index(url):
    """Synthetic inventories: core + APCP buckets in pgrb2a, the 'b' profile fields in pgrb2b."""
    hour = int(url[-3:])
    part = "a" if ".pgrb2a." in url else "b"
    lines = []
    if part == "a":
        lines += [("TMP", "2 m above ground", f"{hour} hour fcst"), ("TMP", "850 mb", f"{hour} hour fcst"),
                  ("APCP", "surface", f"{hour - 6}-{hour} hour acc fcst")]
        lines += [(v, lv, f"{hour} hour fcst") for n, (_, v, lv, *_r) in P.SOURCES.items()
                  if n in ("t925", "t700", "w850", "pwat")]
    else:
        lines += [(v, lv, f"{hour} hour fcst") for n, (_, v, lv, *_r) in P.SOURCES.items()
                  if n in ("t800", "t600", "q700", "w700")]
    return [(i, None, ["%d" % (i + 1), str(i), "d=x", v, lv, st]) for i, (v, lv, st) in enumerate(lines)]


def fake_checked(date, url, rec, points, end):
    var, level = rec[2][3], rec[2][4]
    units = {"TMP": "K", "APCP": "kg m**-2", "SPFH": "kg kg**-1", "VVEL": "Pa s**-1", "PWAT": "kg m**-2"}[var]
    value = {"TMP": 270.0, "APCP": 1.5, "SPFH": 0.003, "VVEL": -0.2, "PWAT": 12.0}[var]
    return {"values": [value] * len(points), "units": units, "data_date": int(date), "data_time": 0, "end_step": end}


class OpsTests(unittest.TestCase):
    def test_calendar_is_test_window_cold_season_only(self):
        c = O.calendar()
        days = [dt.datetime.strptime(d, "%Y%m%d").date() for d in c]
        self.assertEqual(len(c), len(set(c)))
        self.assertEqual(min(days), dt.date(2020, 10, 1))
        self.assertLessEqual(max(days), dt.date(2025, 3, 31))
        self.assertTrue(all(d.month in (1, 2, 3, 10, 11, 12) or (d.month == 9 and d.day >= 17) for d in days))
        self.assertFalse(any(d.year < 2020 for d in days))  # no development season leaks in
        self.assertEqual(c, O.calendar())  # deterministic

    def test_url_maps_members(self):
        self.assertEqual(O.url("20210105", "p03", 24, "b"),
                         "https://noaa-gefs-pds.s3.amazonaws.com/gefs.20210105/00/atmos/pgrb2bp5/gep03.t00z.pgrb2b.0p50.f024")
        self.assertIn("gec00.t00z.pgrb2a.0p50.f006", O.url("20210105", "c00", 6, "a"))

    def test_stations_fixed_order_and_count(self):
        st = O.stations()
        self.assertEqual(len(st), 540)
        self.assertEqual(len({s["id"] for s in st}), 540)
        self.assertEqual([s["scope"] for s in st[:141]], ["inner"] * 141)

    def test_extract_complete_rows_and_precip_sum(self):
        core, prof, err = O.extract("20210105", "c00", PTS, set(), set(), index=fake_index, checked=fake_checked)
        self.assertEqual(err, [])
        self.assertEqual({(r["member"], r["lead_hours"], r["field"]) for r in core},
                         {k for k in S.EXPECTED if k[0] == "c00"})
        self.assertEqual({(r["member"], r["step_hours"], r["field"]) for r in prof},
                         {k for k in P.EXPECTED if k[0] == "c00"})
        p24 = [r for r in core if r["field"] == "precip24"]
        self.assertTrue(all(r["values"] == [6.0, 6.0] for r in p24))  # four 6 h buckets of 1.5 mm

    def test_missing_message_is_an_error_not_a_fill(self):
        def no_spfh(url):
            return [r for r in fake_index(url) if r[2][3] != "SPFH"]
        core, prof, err = O.extract("20210105", "p01", PTS, set(), set(), index=no_spfh, checked=fake_checked)
        self.assertFalse(any(r["field"] == "q700" for r in prof))
        self.assertEqual(sum(e.get("field") == "q700" for e in err), len(P.STEPS))

    def test_skips_rows_already_done(self):
        done = {k for k in S.EXPECTED if k[0] == "c00"}
        core, _, _ = O.extract("20210105", "c00", PTS, done, set(), index=fake_index, checked=fake_checked)
        self.assertEqual(core, [])

    def test_validate_rejects_wrong_point_count(self):
        m = {"fingerprint": "f", "points": [{}] * 2}
        core, prof, _ = O.extract("20210105", "c00", PTS, set(), set(), index=fake_index, checked=fake_checked)
        s = dict(schema=1, fingerprint="f", attempts=1, core_rows=core, profile_rows=prof,
                 core_ok=False, profile_ok=False, core_complete=False)
        self.assertIs(O.validate(s, m), s)
        with self.assertRaises(ValueError):
            O.validate(s, {"fingerprint": "f", "points": [{}] * 3})


if __name__ == "__main__":
    unittest.main()
