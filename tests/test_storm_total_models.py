import datetime as dt
import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_models as M

D = dt.date


class StormIds(unittest.TestCase):
    def test_overlapping_windows_share_a_storm(self):
        rows = [dict(start=D(2010, 1, 1), end=D(2010, 1, 2)), dict(start=D(2010, 1, 2), end=D(2010, 1, 3)),
                dict(start=D(2010, 1, 9), end=D(2010, 1, 9))]
        ids = M.storm_ids(rows)
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])


class Features(unittest.TestCase):
    def test_cold_precip_uses_only_cold_members_and_storm_days(self):
        # fields (t2m, t850, precip24) x 5 members x 1 point
        cold = np.array([[[270.0]] * 5, [[265.0]] * 5, [[10.0]] * 5])[:, :, 0][:, :, None]
        warm = np.array([[[280.0]] * 5, [[275.0]] * 5, [[10.0]] * 5])[:, :, 0][:, :, None]
        arch = {D(2010, 1, 1): {24: cold, 48: warm, 72: cold}}
        f = M.features(arch, 0, D(2010, 1, 1), 2)
        self.assertAlmostEqual(f["precip_mean_mm"], 20.0)
        self.assertAlmostEqual(f["cold_precip_mm"], 10.0)
        self.assertAlmostEqual(f["cold_share"], 0.5)
        self.assertIsNone(M.features(arch, 0, D(2010, 1, 2), 1))


if __name__ == "__main__":
    unittest.main()
