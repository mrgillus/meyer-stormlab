import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import short_range_score as S  # noqa: E402


def test_csi_and_not_ready_below_thresholds():
    f, o = np.array([1, 1, 0, 0], bool), np.array([1, 0, 1, 0], bool)
    assert S.csi(f, o) == 1 / 3
    rows = [dict(valid=f"2026-12-{d:02d}", mode="rain", global_n=2, HRRR=1, RRFS=0) for d in range(1, 11)]
    obs = {("rain", r["valid"]): True for r in rows}
    rep = S.report(rows, obs)["rain"]
    assert rep == dict(days=10, event_days=10, ready=False)          # < 30 days: no scores computed


def test_unlabelled_or_unknown_days_are_skipped():
    rows = [dict(valid="2026-12-01", mode="rain", global_n="", HRRR=1, RRFS=0),
            dict(valid="2026-12-02", mode="rain", global_n=1, HRRR="", RRFS=0),
            dict(valid="2026-12-03", mode="rain", global_n=1, HRRR=1, RRFS=0)]
    assert S.report(rows, {})["rain"]["days"] == 0
