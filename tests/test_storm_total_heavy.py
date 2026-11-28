import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_heavy as H


class Contingency(unittest.TestCase):
    def test_station_and_storm_counts(self):
        rows = [dict(storm=1, observed_in=5, m=6), dict(storm=1, observed_in=1, m=5),   # hit + false alarm, storm hit
                dict(storm=2, observed_in=4.5, m=1),                                     # miss
                dict(storm=3, observed_in=0, m=4)]                                       # false alarm
        c = H.contingency(rows, "m")
        self.assertEqual((c["station"]["hits"], c["station"]["misses"], c["station"]["false_alarms"]), (1, 1, 2))
        self.assertEqual((c["storm"]["hits"], c["storm"]["misses"], c["storm"]["false_alarms"]), (1, 1, 1))


class Reliability(unittest.TestCase):
    def test_perfect_forecast_has_full_skill(self):
        y = np.array([1, 0, 1, 0])
        r = H.reliability(y.astype(float), y.astype(bool), np.full(4, .5))
        self.assertEqual(r["brier_skill_score"], 1.0)


if __name__ == "__main__":
    unittest.main()
