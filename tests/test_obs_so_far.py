import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import obs_so_far as O  # noqa: E402
import event_analysis as ea  # noqa: E402

NOW = dt.datetime(2026, 12, 6, 18, 5, tzinfo=dt.timezone.utc)


def row(st, valid, metar, kind="routine"):
    return {"station": st, "valid": valid, "kind": kind, "metar": metar}


class SoFarTests(unittest.TestCase):
    def test_totals_now_and_missing(self):
        rows = [row("KSTL", "2026-12-06 17:51", "KSTL 061751Z 18010KT 5SM -RA BR OVC010 10/09 A2990 RMK AO2 P0004"),
                row("KSTL", "2026-12-06 16:51", "KSTL 061651Z 18010KT 10SM OVC020 10/08 A2990 RMK AO2"),
                row("KSTL", "2026-12-06 15:51", "KSTL 061551Z 18010KT 3SM RA OVC015 10/09 A2990 RMK AO2 P0012"),
                row("KSTL", "2026-12-06 17:51", "KSTL 061751Z 18010KT 5SM -RA BR OVC010 10/09 A2990 RMK AO2 P0004")]
        s = O.summarize(rows, NOW)["stations"]
        self.assertEqual(s["KSTL"]["weather_now"], "-RA BR")
        self.assertEqual(s["KSTL"]["rain"]["last_1h"], "0.04 in")
        self.assertEqual(s["KSTL"]["rain"]["last_3h"], "0.16 in")
        self.assertIn("3 of 6 hourly reports missing", s["KSTL"]["rain"]["last_6h"])
        self.assertEqual(s["KSUS"]["weather_now"], "no recent report")
        self.assertEqual(s["KSUS"]["rain"]["last_1h"], "no routine reports")

    def test_sensor_flag_and_thunder(self):
        rows = [row("KBLV", "2026-12-06 17:55", "KBLV 061755Z 20012KT 2SM TSRA OVC008 12/11 A2985 RMK AO2 PNO")]
        s = O.summarize(rows, NOW)["stations"]["KBLV"]
        self.assertEqual(s["rain"]["last_1h"], "unavailable (sensor flag)")
        self.assertTrue(s["thunder_last_6h"])

    def test_backup_weather_now_only(self):
        latest = {"KSTL": ("2026-12-06T17:51:00+00:00", "KSTL 061751Z 18010KT 5SM -RA BR OVC010 10/09 A2990 RMK AO2 P0004"),
                  "KSUS": ("2026-12-06T12:00:00+00:00", "KSUS 061200Z 00000KT 10SM CLR 05/01 A3000")}
        b = O.backup_summary(latest, NOW)
        self.assertEqual(b["stations"]["KSTL"]["weather_now"], "-RA BR")
        self.assertEqual(b["stations"]["KSTL"]["rain"]["last_1h"], "unavailable (backup source)")
        self.assertEqual(b["stations"]["KSUS"]["weather_now"], "no recent report")  # older than 2 h
        self.assertEqual(b["stations"]["KCPS"]["weather_now"], "no recent report")
        self.assertIn("backup", b["source"])

    def test_event_near(self):
        d = dt.date(2026, 12, 6)
        self.assertTrue(ea.event_near([{"start_date": "2026-12-07", "end_date": "2026-12-08"}], d))
        self.assertTrue(ea.event_near([{"start_date": "2026-12-04", "end_date": "2026-12-06"}], d))
        self.assertFalse(ea.event_near([{"start_date": "2026-12-12", "end_date": "2026-12-15"}], d))


if __name__ == "__main__":
    unittest.main()
