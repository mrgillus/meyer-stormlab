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


def test_calibration_skips_winter_without_heavy_training_cases():
    rng = np.random.default_rng(1)
    seasons = np.repeat([2001, 2002, 2003], 40)
    y = np.zeros(120)
    y[80:90] = 1                       # heavy cases only in 2003
    X = np.column_stack([y + rng.normal(0, .3, 120), rng.normal(size=120)])
    raw, cal = C.calibrated_oof(X, y, seasons, np.ones(120, bool))
    assert np.isnan(cal[seasons == 2003]).all()


def test_summaries_handle_nothing_scored():
    p, y = np.full(4, np.nan), np.array([0, 1, 0, 0], float)
    assert C.prob_summary(p, y, np.full(4, .25))["n"] == 0
    assert C.brier_boot(p, p, y, np.arange(4), np.random.default_rng(0)) is None
