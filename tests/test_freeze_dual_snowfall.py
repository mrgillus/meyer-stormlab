import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import freeze_dual_snowfall as F
import joblib
import numpy as np

def row(cold=5.08, season=2019, observed=4):
    return dict({k:1.0 for k in F.T.FEATS}, cold_precip_mm=cold, season=season, observed_in=observed)

class FreezeTests(unittest.TestCase):
    def test_boundary_and_weights(self):
        rows=[row(5.07,observed=1),row(5.08,observed=4)]
        with patch.object(F,"HistGradientBoostingRegressor") as cls:
            F.fit(rows)
            calls=cls.return_value.fit.call_args_list
            self.assertEqual(len(calls),4)
            for call,expected in zip(calls,([1,1],[1],[2,5],[5])):
                np.testing.assert_array_equal(call.kwargs["sample_weight"],expected)
    def test_invalid(self):
        for r in (row(season=2020),row(float("nan")),row(observed=-1)):
            with self.assertRaises(ValueError):
                F.arrays([r])
    def test_roundtrip(self):
        rows=[row(5.07,observed=1),row(5.08,observed=4)]*20
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"freeze"
            m=F.freeze(rows,{},out,{"source":"synthetic"})
            self.assertEqual(m["artifact_sha256"],F.digest((out/"heads.joblib").read_bytes()))
            models=joblib.load(out/"heads.joblib")
            self.assertEqual(F.predict(models,row()),F.predict(F.fit(rows),row()))
            with self.assertRaises(FileExistsError):
                F.freeze(rows,{},out,{})
if __name__=="__main__":
    unittest.main()
