import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gefs_station_profiles as P


class Manifest(unittest.TestCase):
    def test_points_copied_from_parent_and_fingerprint_stable(self):
        a, b = P.build_manifest(), P.build_manifest()
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        self.assertEqual(len(a["points"]), 141)
        self.assertEqual(P.manifest()["fingerprint"], a["fingerprint"])


class Validate(unittest.TestCase):
    def shard(self, rows, complete=False):
        m = P.manifest()
        return dict(schema=1, date="20000311", fingerprint=m["fingerprint"], attempts=1, rows=rows,
                    errors=[], core_complete=complete), m

    def row(self, field, value):
        return dict(member="c00", step_hours=24, field=field, units="K", values=[value] * 141)

    def test_out_of_range_temperature_rejected(self):
        s, m = self.shard([self.row("t700", 400.0)])
        with self.assertRaises(ValueError):
            P.validate(s, m)

    def test_partial_shard_accepted_and_flagged_incomplete(self):
        s, m = self.shard([self.row("t700", 262.0)])
        self.assertFalse(P.validate(s, m)["core_complete"])
        s["core_complete"] = True
        with self.assertRaises(ValueError):
            P.validate(s, m)


if __name__ == "__main__":
    unittest.main()
