"""Storm-total snowfall models on the station-dense labels, leave-one-winter-out.

Labels: data/storm_total_labels_stations (clock-independent storm totals, 141
GHCN stations). Features: the GEFS reforecast from the storm's first UTC day
(init S, +24/+48/+72 h for storm days S, S+1, S+2), five members, at the
station's own grid point. Nothing from after the init is used.

Models (hyperparameters fixed before evaluation, never tuned on these folds):
  physical_10to1   ensemble-mean precip x 10:1 where t2m <= 1 C and t850 <= 0 C
  corrected        non-negative linear blend of cold and marginal-temperature
                   precip (no intercept), refit on each training fold
  tree             gradient boosting on ensemble precip/temperature summaries

Evaluation: each winter (Sep-Aug season) is held out in turn and the models are
fit on all other winters. Results are reported per station-storm and per storm
(stations hit by one storm are correlated, so each storm gets equal weight),
with storm-bootstrap intervals for the difference from the physical baseline.
Research only; nothing is promoted.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from scipy.optimize import nnls
from sklearn.ensemble import HistGradientBoostingRegressor
import storm_total_labels as L

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data/storm_total_labels_stations/labels.csv.gz"
OUT = ROOT / "data/storm_total_models"
COLD_T2M, COLD_T850 = 274.15, 273.15      # same cold test as storm_total_rescore
MARG_T2M, MARG_T850 = 276.15, 274.15      # marginal band just above it
FEATURES = ("days", "precip_mean_mm", "precip_member_max_mm", "precip_member_min_mm", "cold_precip_mm",
            "marginal_precip_mm", "cold_share", "t2m_min_c", "t850_min_c", "t2m_pw_c", "t850_pw_c",
            "doy_sin", "doy_cos")
TREE = dict(max_iter=300, learning_rate=0.05, max_depth=3, min_samples_leaf=20, l2_regularization=1.0, random_state=0)
CLASSES = (("all", 0, math.inf), ("observed_0", 0, 1e-9), ("observed_lt_1in", 1e-9, 1), ("observed_1_4in", 1, 4),
           ("observed_ge_4in", 4, math.inf), ("observed_ge_6in", 6, math.inf))
BOOT = 2000


def features(arch, i, start, days):
    """Feature dict for station point i, storm starting on UTC day `start`, or None if any lead is missing."""
    init = arch.get(start, {})
    leads = [24 * (k + 1) for k in range(days)]
    if not all(l in init for l in leads):
        return None
    t2m = np.array([init[l][0, :, i] for l in leads])          # (days, members) K
    t850 = np.array([init[l][1, :, i] for l in leads])
    pr = np.maximum(np.array([init[l][2, :, i] for l in leads]), 0)   # mm
    cold = (t2m <= COLD_T2M) & (t850 <= COLD_T850)
    marg = ~cold & (t2m <= MARG_T2M) & (t850 <= MARG_T850)
    member_tot = pr.sum(0)
    w = pr.sum()
    doy = start.timetuple().tm_yday
    return dict(days=days, precip_mean_mm=float(member_tot.mean()), precip_member_max_mm=float(member_tot.max()),
                precip_member_min_mm=float(member_tot.min()),
                cold_precip_mm=float((pr * cold).sum(0).mean()), marginal_precip_mm=float((pr * marg).sum(0).mean()),
                cold_share=float((pr * cold).sum() / w) if w > 0 else float(cold.mean()),
                t2m_min_c=float(t2m.mean(1).min() - 273.15), t850_min_c=float(t850.mean(1).min() - 273.15),
                t2m_pw_c=float(((t2m * pr).sum() / w if w > 0 else t2m.mean()) - 273.15),
                t850_pw_c=float(((t850 * pr).sum() / w if w > 0 else t850.mean()) - 273.15),
                doy_sin=math.sin(2 * math.pi * doy / 365.25), doy_cos=math.cos(2 * math.pi * doy / 365.25))


def storm_ids(rows):
    """Cluster station-events into storms: windows that overlap in UTC days are one storm."""
    order = sorted(range(len(rows)), key=lambda k: rows[k]["start"])
    sid, cur, cur_end = [None] * len(rows), -1, None
    for k in order:
        r = rows[k]
        if cur_end is None or r["start"] > cur_end:
            cur += 1
            cur_end = r["end"]
        cur_end = max(cur_end, r["end"])
        sid[k] = cur
    return sid


def fit_corrected(X, y):
    A = np.column_stack([X[:, FEATURES.index("cold_precip_mm")], X[:, FEATURES.index("marginal_precip_mm")]]) / 25.4
    coef, _ = nnls(A, y)
    return coef


def predict_corrected(coef, X):
    A = np.column_stack([X[:, FEATURES.index("cold_precip_mm")], X[:, FEATURES.index("marginal_precip_mm")]]) / 25.4
    return A @ coef


def metrics(rows, key, lo, hi):
    rr = [r for r in rows if lo <= r["observed_in"] < hi]
    if not rr:
        return None
    err = np.array([r[key] - r["observed_in"] for r in rr])
    storms = {}
    for r, e in zip(rr, err):
        storms.setdefault(r["storm"], []).append(e)
    storm_mae = np.array([np.mean(np.abs(v)) for v in storms.values()])
    truth = sum(r["observed_in"] for r in rr)
    return dict(n=len(rr), storms=len(storms), mae_in=round(float(np.abs(err).mean()), 3),
                bias_in=round(float(err.mean()), 3), storm_weighted_mae_in=round(float(storm_mae.mean()), 3),
                ratio_pred_to_truth=round(float(sum(r[key] for r in rr) / truth), 3) if truth > 0 else None)


def bootstrap_diff(rows, key, base, lo, hi, rng):
    """Storm-bootstrap 90% interval of storm-weighted MAE(key) - MAE(base)."""
    rr = [r for r in rows if lo <= r["observed_in"] < hi]
    storms = {}
    for r in rr:
        storms.setdefault(r["storm"], []).append(abs(r[key] - r["observed_in"]) - abs(r[base] - r["observed_in"]))
    d = np.array([np.mean(v) for v in storms.values()])
    if len(d) < 5:
        return None
    sims = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(BOOT)]
    return dict(storms=len(d), mean_diff_in=round(float(d.mean()), 3),
                p05=round(float(np.percentile(sims, 5)), 3), p95=round(float(np.percentile(sims, 95)), 3),
                share_of_storms_improved=round(float((d < 0).mean()), 3))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest, arch, digest = L.load_station_archive()
    with gzip.open(LABELS, "rt") as f:
        labels = list(csv.DictReader(f))
    rows, skipped = [], 0
    for r in labels:
        s, e = dt.date.fromisoformat(r["start_utc"]), dt.date.fromisoformat(r["end_utc"])
        i = int(r["point_index"])
        if manifest["points"][i]["label"] != r["station"]:
            raise ValueError("Station/point mismatch")
        f = features(arch, i, s, int(r["days"]))
        if f is None:
            skipped += 1
            continue
        rows.append(dict(station=r["station"], start=s, end=e, season=L.season(s), split=r["split"],
                         observed_in=float(r["observed_in"]), **f))
    for r, k in zip(rows, storm_ids(rows)):
        r["storm"] = k
    X = np.array([[r[k] for k in FEATURES] for r in rows])
    y = np.array([r["observed_in"] for r in rows])
    seasons = np.array([r["season"] for r in rows])
    coefs = {}
    for g in sorted(set(seasons)):
        tr, te = seasons != g, seasons == g
        coef = fit_corrected(X[tr], y[tr])
        coefs[int(g)] = [round(float(c), 3) for c in coef]
        tree = HistGradientBoostingRegressor(**TREE).fit(X[tr], y[tr])
        pc, pt = predict_corrected(coef, X[te]), np.maximum(tree.predict(X[te]), 0)
        for k, j in enumerate(np.flatnonzero(te)):
            rows[j]["corrected"] = round(float(pc[k]), 3)
            rows[j]["tree"] = round(float(pt[k]), 3)
    for r in rows:
        r["physical_10to1"] = round(r["cold_precip_mm"] * 10 / 25.4, 3)
    rng = np.random.default_rng(0)
    models = ("physical_10to1", "corrected", "tree")
    results = {}
    for scope, keep in (("all_winters", lambda r: True), ("test_winters_2016_2018", lambda r: r["split"] == "test")):
        rr = [r for r in rows if keep(r)]
        results[scope] = dict(
            metrics={m: {c: metrics(rr, m, lo, hi) for c, lo, hi in CLASSES} for m in models},
            vs_physical={m: {c: bootstrap_diff(rr, m, "physical_10to1", lo, hi, rng) for c, lo, hi in CLASSES[3:]}
                         for m in models[1:]})
    heavy = sorted({r["storm"] for r in rows if r["observed_in"] >= 4})
    with gzip.open(OUT / "predictions.csv.gz", "wt", newline="") as f:
        keys = ["station", "start", "end", "season", "split", "storm", "observed_in", *models, *FEATURES]
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  labels_sha256=hashlib.sha256(LABELS.read_bytes()).hexdigest(),
                  archive_fingerprint=manifest["fingerprint"], archive_snapshot_sha256=digest,
                  method="leave_one_winter_out", winters=len(set(seasons)), station_events=len(rows),
                  skipped_missing_features=skipped, storms=len({r["storm"] for r in rows}),
                  storms_with_a_station_ge4in=len(heavy), features=list(FEATURES), tree_hyperparameters=TREE,
                  corrected_coefficients_in_per_in={"columns": ["cold_precip", "marginal_precip"], "by_held_out_winter": coefs},
                  results=results,
                  notes=["Positive bias = prediction too high. MAE intervals are storm-bootstrap 90% (resampling storms, not stations).",
                         "Negative vs_physical diff = better than the 10:1 baseline.",
                         "Hyperparameters fixed in advance; no tuning on these folds. Test winters were never used to choose anything.",
                         "Station point totals; one init per storm (the storm's first UTC day). Research only, not promoted."])
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    print(json.dumps({k: r[k] for k in ("station_events", "storms", "storms_with_a_station_ge4in", "winters", "skipped_missing_features")}))
    for scope, res in r["results"].items():
        print("==", scope)
        for m, cl in res["metrics"].items():
            print(m, {c: (v["n"], v["storms"], v["mae_in"], v["bias_in"], v["storm_weighted_mae_in"], v["ratio_pred_to_truth"]) for c, v in cl.items() if v})
        print("vs physical", json.dumps(res["vs_physical"]))
