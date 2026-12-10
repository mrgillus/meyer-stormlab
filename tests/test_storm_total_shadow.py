import datetime as dt
import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_shadow as Z
import storm_total_labels as L


def fake_extract(precip_by_lead, t2m=268.0):
    """Synthetic per-member extract: cold, with the given ensemble precip per lead at 2 points."""
    def ex(date, member, points):
        core = {}
        for lead in Z.CORE_LEADS:
            core[(lead, "t2m")] = [t2m] * len(points)
            core[(lead, "t850")] = [265.0] * len(points)
            core[(lead, "precip24")] = [precip_by_lead.get(lead, 0.0)] * len(points)
        prof = {}
        vals = {"t925": 266.0, "t800": 264.0, "t700": 262.0, "t600": 255.0, "q700": 0.002, "w850": -0.3,
                "w700": -0.4, "pwat": 12.0}
        for name in vals:
            for step in Z.PROF_STEPS:
                prof[(member, step, name)] = np.full(len(points), vals[name])
        return core, prof
    return ex


class Model:
    def predict(self, x):
        return np.array([5.0])


class ShadowTests(unittest.TestCase):
    pts = [dict(label="A", scope="inner", lat=38.6, lon=-90.2), dict(label="B", scope="ring", lat=39.0, lon=-91.0)]
    models = {k + "_" + s: Model() for k in ("amount", "heavy") for s in ("general", "regime")}

    def test_storm_two_days_ahead_is_found_and_scored(self):
        init = dt.date(2026, 1, 10)
        # dry I, I+1; wet I+2 (lead 72 h); dry I+3, I+4
        rows, lead24 = Z.run(init, self.pts, self.models, extract=fake_extract({72: 12.0}))
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual((r["start"], r["lead_days"], r["days"]), ("2026-01-12", 2, 1))
        self.assertTrue(r["heavy_flag"])
        self.assertAlmostEqual(r["cold_precip_mm"], 12.0)
        self.assertEqual(len(lead24), 2)

    def test_lead_one_needs_previous_init(self):
        init = dt.date(2026, 1, 10)
        ex = fake_extract({48: 12.0})   # wet I+1; ring needs day I-1
        self.assertEqual(Z.run(init, self.pts, self.models, extract=ex)[0], [])
        rows, _ = Z.run(init, self.pts, self.models, prev_lead24=[0.0, 0.0], extract=ex)
        self.assertEqual({r["lead_days"] for r in rows}, {1})

    def test_too_far_or_lead_zero_not_kept(self):
        init = dt.date(2026, 1, 10)
        P_ = {init + dt.timedelta(days=k): 0.0 for k in range(-1, 7)}
        P_[init] = 5.0
        self.assertEqual(Z.windows(init, P_), [])


if __name__ == "__main__":
    unittest.main()
