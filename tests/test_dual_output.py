import unittest
from scripts.dual_output import dual_output, summarize

class DualOutputTests(unittest.TestCase):
    def test_heads(self):
        self.assertEqual(dual_output(1, 4), {"expected_accumulation_in": 1,
            "heavy_signal_in": 4, "heavy_signal_ge4": True})
        self.assertFalse(dual_output(5, 3)["heavy_signal_ge4"])

    def test_storm_aggregation(self):
        rows = [dict(storm="a", combined=2, weighted=5, observed_in=4),
                dict(storm="a", combined=0, weighted=0, observed_in=0),
                dict(storm="b", combined=0, weighted=5, observed_in=0),
                dict(storm="c", combined=4, weighted=3, observed_in=4)]
        s = summarize(rows)
        self.assertEqual((s["hits"], s["misses"], s["false_alarms"]), (1,1,1))
        self.assertAlmostEqual(s["storm_weighted_mae_in"], 1/3)
        self.assertAlmostEqual(s["csi"], 1/3)
        self.assertFalse(s["prospective"])

    def test_invalid(self):
        for x in (float("nan"), float("inf"), -1):
            with self.assertRaises(ValueError):
                dual_output(x, 0)
        with self.assertRaises(ValueError):
            summarize([])
