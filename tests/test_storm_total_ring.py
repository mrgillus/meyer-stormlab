import datetime as dt
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_ring as R
import storm_total_labels as L

MEMBERS = list(L.MEMBERS)


def archive(days, wet):
    """Two points; point 0 wet on `wet` days, cold, 10 mm per member."""
    arch = {}
    for d in days:
        for lead in (24, 48, 72):
            a = np.zeros((3, 5, 2))
            a[0], a[1] = 270.0, 265.0
            if d + dt.timedelta(days=lead // 24 - 1) in wet:
                a[2, :, 0] = 10.0
            arch.setdefault(d, {})[lead] = a
    return arch


def profiles(days):
    return {d: {(m, s, f): [260.0, 260.0] for m in MEMBERS for s in range(12, 73, 12) for f in R.PROFILE_FIELDS}
            for d in days}


def test_edge_winter_storm_is_labeled_with_edge_split():
    start = dt.date(2019, 12, 1)
    days = [start + dt.timedelta(days=k) for k in range(10)]
    storm = dt.date(2019, 12, 5)
    obs = {("S", (storm + dt.timedelta(days=k)).isoformat()): ("measured", 2.0) for k in (-1, 0, 1)}
    rows, _ = R.station_labels("ring", [("S", 0)], archive(days, {storm}), obs)
    assert len(rows) == 1 and rows[0]["split"] == "edge" and rows[0]["observed_in"] == 6.0


def test_one_day_earlier_features_use_previous_init():
    start = dt.date(2010, 1, 1)
    days = [start + dt.timedelta(days=k) for k in range(10)]
    storm = dt.date(2010, 1, 5)
    arch, prof = archive(days, {storm}), profiles(days)
    row = dict(source="ring", station="S", point_index=0, start=storm, end=storm, days=1)
    a, b = R.with_features(row, arch, prof, MEMBERS, 0), R.with_features(row, arch, prof, MEMBERS, 1)
    assert a["precip_mean_mm"] == b["precip_mean_mm"] == 10.0
    del prof[storm - dt.timedelta(days=1)]
    assert R.with_features(row, arch, prof, MEMBERS, 1) is None
