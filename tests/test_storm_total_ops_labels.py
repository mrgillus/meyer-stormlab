import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_ops_labels as T  # noqa: E402

CSV = "\n".join([
    "US1X,20201215,SNOW,51,,,N,",       # kept: 2.0 in
    "US1X,20201216,SNOW,0,T,,N,",       # kept: trace
    "US1X,20201217,SNOW,10,,X,N,",      # quality flag: dropped
    "US1X,20201218,SNOW,10,P,,N,",      # provisional: dropped
    "US1X,20200315,SNOW,30,,,N,",       # development season: dropped
    "US1X,20210915,SNOW,30,,,N,",       # September: dropped (same months as development)
    "US1X,20250901,SNOW,30,,,N,",       # after the test window: dropped
    "US1X,20210110,PRCP,30,,,N,",       # not snow
    "US2Y,20210110,SNOW,30,,,N,",       # other station
])


class LabelTests(unittest.TestCase):
    def test_parse_snow_quality_and_window(self):
        rows = T.parse_snow(CSV, "US1X")
        self.assertEqual([r[1] for r in rows], ["2020-12-15", "2020-12-16"])
        self.assertEqual(rows[1][3], "T")

    def test_window_bounds(self):
        self.assertEqual((T.FIRST.isoformat(), T.LAST.isoformat()), ("2020-10-01", "2025-08-24"))


if __name__ == "__main__":
    unittest.main()
