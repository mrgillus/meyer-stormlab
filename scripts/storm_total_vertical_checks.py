"""Two checks on the vertical-profile heavy-snow models before any live use.

1. Calibration. The in-regime P(>=4") classifier is recalibrated with Platt
   scaling (logistic regression on the logit of the raw probability), fit
   only on inner leave-one-winter-out predictions from the training winters
   of each outer fold. The held-out winter never touches the calibrator.
   Platt was chosen in advance over isotonic (fewer parameters for ~700
   regime cases and ~70 heavy station-events).

2. One-day-earlier init. The same models are refit using the init one day
   before the storm (storm day k from lead 24(k+2) h; profile steps
   24(k+1)+12 and 24(k+1)+24). The archives reach +72 h, so only storms of
   1-2 days can be scored at both inits; both inits are scored on exactly
   that subset. The regime test uses each init's own forecast cold precip.

Same features (storm_total_models.FEATURES + storm_total_vertical.VERTICAL),
hyperparameters and storm clustering as before. Research only; nothing promoted.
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
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
import storm_total_labels as L
import storm_total_models as M
import storm_total_heavy as H
import storm_total_profiles as P
import storm_total_vertical as V

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/storm_total_vertical_checks"
BOOT = 2000
EPS = 1e-4


def logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def raw_oof(X, y, seasons, inside, keep):
    """Out-of-fold P(>=4") inside the regime, folds = winters in `keep`."""
    p = np.full(len(y), np.nan)
    for g in sorted(set(seasons[keep])):
        tr, te = keep & inside & (seasons != g), keep & inside & (seasons == g)
        if te.any() and tr.any() and y[tr].any():
            p[te] = HistGradientBoostingClassifier(**H.CLF).fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
    return p


def calibrated_oof(X, y, seasons, inside):
    raw = raw_oof(X, y, seasons, inside, np.ones(len(y), bool))
    cal = np.full(len(y), np.nan)
    for g in sorted(set(seasons)):
        te = inside & (seasons == g)
        if not te.any():
            continue
        inner = raw_oof(X, y, seasons, inside, seasons != g)
        ok = np.isfinite(inner)
        if len(set(y[ok])) < 2:      # no heavy case in the inner predictions: no calibrator, winter left unscored
            continue
        lr =LogisticRegression(C=1e6).fit(logit(inner[ok])[:, None], y[ok])
        cal[te] = lr.predict_proba(logit(raw[te])[:, None])[:, 1]
    return raw, cal


def climatology(y, seasons, inside):
    base = np.full(len(y), np.nan)
    for g in sorted(set(seasons)):
        te, tr = inside & (seasons == g), inside & (seasons != g)
        base[te] = y[tr].mean()
    return base


def ece(p, y):
    ok = np.isfinite(p)
    p, y = p[ok], y[ok]
    edges = np.array([0, .1, .25, .5, .75, 1.01])
    k = np.digitize(p, edges) - 1
    return round(float(sum(abs(p[k == b].mean() - y[k == b].mean()) * (k == b).sum() for b in range(5) if (k == b).any()) / len(p)), 4)


def brier_boot(a, b, y, storms, rng):
    """Storm-bootstrap 90% interval of Brier(a) - Brier(b)."""
    ok = np.isfinite(a) & np.isfinite(b)
    if not ok.any():
        return None
    a, b, y, storms = a[ok], b[ok], y[ok], storms[ok]
    groups = [np.flatnonzero(storms == s) for s in np.unique(storms)]
    d = []
    for _ in range(BOOT):
        k = np.concatenate([groups[j] for j in rng.integers(0, len(groups), len(groups))])
        d.append(np.mean((a[k] - y[k]) ** 2) - np.mean((b[k] - y[k]) ** 2))
    return dict(storms=len(groups), diff=round(float(np.mean((a - y) ** 2) - np.mean((b - y) ** 2)), 4),
                p05=round(float(np.percentile(d, 5)), 4), p95=round(float(np.percentile(d, 95)), 4))


def prob_summary(p, y, base):
    """Reliability on finite forecasts; n says how many were scored."""
    if not np.isfinite(p).any():
        return dict(n=0, brier_skill_score=None, ece=None, bins=[])
    r = H.reliability(p, y.astype(bool), base)
    r["ece"] = ece(p, y)
    return r


def arrays(rows, feats):
    X = np.array([[r[k] for k in feats] for r in rows])
    y = np.array([r["observed_in"] >= H.HEAVY_IN for r in rows], float)
    seasons = np.array([r["season"] for r in rows])
    inside = np.array([r["cold_precip_mm"] >= H.REGIME_MM for r in rows])
    storms = np.array([r["storm"] for r in rows])
    return X, y, seasons, inside, storms


def calibration_check(rows, rng):
    feats = list(M.FEATURES) + list(V.VERTICAL)
    X, y, seasons, inside, storms = arrays(rows, feats)
    raw, cal = calibrated_oof(X, y, seasons, inside)
    base = climatology(y, seasons, inside)
    for r, a, b in zip(rows, raw, cal):
        r["p_ge4_raw"] = None if not np.isfinite(a) else round(float(a), 3)
        r["p_ge4_calibrated"] = None if not np.isfinite(b) else round(float(b), 3)
    return dict(raw=prob_summary(raw, y, base), calibrated=prob_summary(cal, y, base),
                raw_where_calibrated=prob_summary(np.where(np.isfinite(cal), raw, np.nan), y, base),
                calibrated_minus_raw_brier=brier_boot(cal, raw, y, storms, rng))


def lead_rows(src, arch, prof, pm, offset):
    """Rows for storms of <= 2 days with features from init (start - offset days)."""
    index = {p["label"]: k for k, p in enumerate(pm["points"])}
    rows = []
    for r in src:
        s, n, i = dt.date.fromisoformat(r["start"]), int(float(r["days"])), index[r["station"]]
        if n > 2:
            continue
        init = s - dt.timedelta(days=offset)
        leads = [24 * (k + 1 + offset) for k in range(n)]
        if init not in prof or not all(l in arch.get(init, {}) for l in leads):
            continue
        shifted = {s: {24 * (k + 1): arch[init][l] for k, l in enumerate(leads)}}
        base = M.features(shifted, i, s, n)
        look = {(m, st - 24 * offset, f): v for (m, st, f), v in prof[init].items()}
        if not all((m, 24 * k + h, "t925") in look for m in pm["members"] for k in range(n) for h in (12, 24)):
            continue
        day_precip = [np.maximum(shifted[s][24 * (k + 1)][2, :, i], 0).mean() for k in range(n)]
        row = dict(station=r["station"], start=s, end=dt.date.fromisoformat(r["end"]), season=int(r["season"]),
                   split=r["split"], storm=int(r["storm"]), observed_in=float(r["observed_in"]), **base)
        row.update(V.vertical_features(look, pm["members"], i, n, day_precip))
        row["physical_10to1"] = round(row["cold_precip_mm"] * 10 / 25.4, 3)
        rows.append(row)
    return rows


def lead_check(rng):
    pm, prof, _ = V.load_profiles()
    _, arch, _ = L.load_station_archive()
    with gzip.open(V.SRC, "rt") as f:
        src = list(csv.DictReader(f))
    by = {off: {(r["station"], r["start"]): r for r in lead_rows(src, arch, prof, pm, off)} for off in (0, 1)}
    common = sorted(set(by[0]) & set(by[1]))
    out = {}
    feature_sets = {"base": list(M.FEATURES), "vertical": list(M.FEATURES) + list(V.VERTICAL)}
    for off in (0, 1):
        rows = [by[off][k] for k in common]
        for tag, feats in feature_sets.items():
            P.run(rows, feats, tag)
        X, y, seasons, inside, storms = arrays(rows, feature_sets["vertical"])
        raw, cal = calibrated_oof(X, y, seasons, inside)
        base = climatology(y, seasons, inside)
        models = ["physical_10to1", "regime_tree_base", "regime_tree_vertical", "tree_vertical"]
        out[f"init_minus_{off}d"] = dict(
            station_events=len(rows), storms=len(set(storms)), regime_station_events=int(inside.sum()),
            storms_with_a_station_ge4in=len({r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}),
            ge4_contingency={m: H.contingency(rows, m) for m in models},
            observed_ge4={m: M.metrics(rows, m, H.HEAVY_IN, math.inf) for m in models},
            all_storms={m: M.metrics(rows, m, 0, math.inf) for m in models},
            vertical_minus_base_obs_ge4=M.bootstrap_diff(rows, "regime_tree_vertical", "regime_tree_base", H.HEAVY_IN, math.inf, rng),
            p_ge4_raw=prob_summary(raw, y, base), p_ge4_calibrated=prob_summary(cal, y, base))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    rows, skipped, digest, inits = V.build()
    calib = calibration_check(rows, rng)
    lead = lead_check(rng)
    with gzip.open(OUT / "calibration_predictions.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["station", "start", "season", "storm", "observed_in", "cold_precip_mm",
                                          "p_ge4_raw", "p_ge4_calibrated"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  source_sha256=hashlib.sha256(V.SRC.read_bytes()).hexdigest(), profile_snapshot_sha256=digest,
                  profile_inits_complete=inits, station_events=len(rows), regime_cold_precip_mm=H.REGIME_MM,
                  calibration_method="Platt scaling on inner leave-one-winter-out predictions (training winters only)",
                  calibration=calib, one_day_earlier=lead,
                  notes=["Probabilities are research output, scored out of fold; never displayed.",
                         "One-day-earlier comparison uses only storms of 1-2 days, identical station-events at both inits.",
                         "Negative brier diff / MAE diff = first model better. Intervals are storm-bootstrap 90%.",
                         "Nothing promoted."])
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    for k in ("raw", "calibrated"):
        c = r["calibration"][k]
        print(k, "BSS", c["brier_skill_score"], "ECE", c["ece"], [(b["forecast"], b["n"], b["mean_forecast"], b["observed_freq"]) for b in c["bins"]])
    print("cal-raw", r["calibration"]["calibrated_minus_raw_brier"])
    for lead, v in r["one_day_earlier"].items():
        print("==", lead, {k: v[k] for k in ("station_events", "storms", "regime_station_events", "storms_with_a_station_ge4in")})
        for m, c in v["ge4_contingency"].items():
            print(f"  {m:22s} storm {c['storm']} | obs>=4 swMAE {v['observed_ge4'][m]['storm_weighted_mae_in']} ratio {v['observed_ge4'][m]['ratio_pred_to_truth']} | all {v['all_storms'][m]['storm_weighted_mae_in']}")
        print("  vert-base obs>=4", v["vertical_minus_base_obs_ge4"])
        for k in ("p_ge4_raw", "p_ge4_calibrated"):
            c = v[k]
            print("  ", k, "BSS", c["brier_skill_score"], "ECE", c["ece"], [(b["forecast"], b["n"], b["observed_freq"]) for b in c["bins"]])
