import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_vertical_checks as C


def test_ece_zero_when_calibrated_per_bin():
    p = np.array([0.05] * 20 + [0.6] * 10)
    y = np.array([1] + [0] * 19 + [1] * 6 + [0] * 4, float)
    assert C.ece(p, y) == 0


def test_climatology_excludes_held_out_winter():
    y = np.array([1, 0, 0, 0], float)
    seasons = np.array([2001, 2001, 2002, 2002])
    base = C.climatology(y, seasons, np.ones(4, bool))
    assert base[0] == 0 and base[2] == 0.5


def test_logit_is_finite_at_edges():
    assert np.isfinite(C.logit(np.array([0.0, 1.0]))).all()
