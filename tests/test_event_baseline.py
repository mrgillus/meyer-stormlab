import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import event_baseline as B


def test_scores_contingency():
    s = B.scores([(True, True), (False, True), (True, False), (False, False), (False, False)])
    assert (s["hits"], s["misses"], s["false_alarms"], s["correct_negatives"]) == (1, 1, 1, 2)
    assert s["csi"] == round(1 / 3, 3) and s["pod"] == 0.5 and s["far"] == 0.5 and s["base_rate"] == 0.4


def test_bucket_edges():
    assert B.bucket(0) == "0-1" and B.bucket(3) == "2-3" and B.bucket(15) == "8-15" and B.bucket(16) is None


def test_region_day_needs_enough_complete_stations(tmp_path, monkeypatch):
    import csv, gzip
    p = tmp_path / "live.csv.gz"
    keys = ["station", "date", "complete", *B.DIRECT, "tmax_f", "tmin_f", "precip_in", "peak_gust_mph"]
    rows = []
    for k, st in enumerate(["A", "B", "C", "D", "E"]):
        base = dict(station=st, complete="True", tmax_f="50", tmin_f="30", precip_in="0", peak_gust_mph="")
        base.update({m: "False" for m in B.DIRECT})
        rows.append(dict(base, date="2026-12-01", rain="True" if k == 0 else "False"))
        if k < 3:
            rows.append(dict(base, date="2026-12-02"))           # only 3 complete stations
    with gzip.open(p, "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    monkeypatch.setattr(B, "OBS", [p])
    obs = B.observed_region()
    assert obs[("rain", "2026-12-01")] is True and obs[("freeze", "2026-12-01")] is True
    assert ("rain", "2026-12-02") not in obs                     # missing, not "no"


def test_fixed_station_rule_ignores_other_stations(tmp_path, monkeypatch):
    import csv, gzip
    p = tmp_path / "live.csv.gz"
    keys = ["station", "date", "complete", *B.DIRECT, "tmax_f", "tmin_f", "precip_in", "peak_gust_mph"]
    base = dict(date="2026-12-01", complete="True", tmax_f="50", tmin_f="40", precip_in="0", peak_gust_mph="")
    base.update({m: "False" for m in B.DIRECT})
    rows = [dict(base, station=s) for s in B.STEP3_STATIONS[:5]] + [dict(base, station="KFYG", fog="True")]
    with gzip.open(p, "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    monkeypatch.setattr(B, "OBS", [p])
    assert B.observed_region()[("fog", "2026-12-01")] is True                       # any of 7 sees KFYG fog
    assert B.observed_region(B.STEP3_STATIONS, 5)[("fog", "2026-12-01")] is False   # fixed 6 ignores KFYG
    assert ("fog", "2026-12-01") not in B.observed_region(B.STEP3_STATIONS, 6)       # too few complete
