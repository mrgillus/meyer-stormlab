import datetime as dt
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import q16_score as Q


class Q16Tests(unittest.TestCase):
    def series(self, start, hours, p, T, s=0.0):
        t = [start + dt.timedelta(hours=k + 1) for k in range(hours)]
        return dict(t=t, p=[p] * hours, T=[T] * hours, s=[s] * hours, idx={x: i for i, x in enumerate(t)})

    def test_window_covers_both_observer_conventions(self):
        h = Q.window_hours(dt.date(2025, 1, 10), dt.date(2025, 1, 10))
        self.assertEqual(h[0], dt.datetime(2025, 1, 8, 13))
        self.assertEqual(h[-1], dt.datetime(2025, 1, 12, 6))

    def test_snow_only_when_cold_and_missing_is_none(self):
        s, e = dt.date(2025, 1, 10), dt.date(2025, 1, 10)
        h = Q.window_hours(s, e)
        cold = self.series(h[0] - dt.timedelta(hours=1), len(h), 0.254, -2.0, 0.1)
        self.assertAlmostEqual(Q.model_total(cold, h), len(h) * 0.1, places=2)
        warm = self.series(h[0] - dt.timedelta(hours=1), len(h), 0.254, 3.0)
        self.assertEqual(Q.model_total(warm, h), 0.0)
        short = self.series(h[0] - dt.timedelta(hours=1), len(h) - 1, 0.254, -2.0)
        self.assertIsNone(Q.model_total(short, h))
        snow, nat = Q.model_total(cold, h, native=True)
        self.assertAlmostEqual(nat, len(h) * 0.1 / 2.54, places=2)

    def test_contingency_and_bias(self):
        storms = [[dict(observed_in=5.0, model={("A", 1): 4.5})], [dict(observed_in=2.0, model={("A", 1): 0.2})]]
        c = Q.contingency(storms, [dict()], ("A", 1), 1.0)
        self.assertEqual((c["hits"], c["misses"], c["false_alarms"]), (1, 1, 1))
        self.assertAlmostEqual(c["csi"], 1 / 3)
        self.assertAlmostEqual(c["frequency_bias"], 1.0)


if __name__ == "__main__":
    unittest.main()
