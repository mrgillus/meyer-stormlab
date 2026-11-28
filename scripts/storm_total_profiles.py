"""Do moisture and synoptic-pattern fields help separate heavy snow from busts?

Paired test on the 29-station storm-total labels (data/storm_total_labels),
where the core GEFS archive also holds z500, mslp and pwat at every station
and at 10 synoptic points. Each model is fit twice, leave-one-winter-out with
the same fixed hyperparameters:
  base      station t2m / t850 / precip summaries (as storm_total_models)
  extended  base + station pwat, mslp, z500 + synoptic-point mslp and z500
Only the feature set differs, so any change is attributable to the new fields.
Scored like storm_total_heavy: >=4" hits / misses / false alarms (station and
storm level), regime MAE, and the >=4" classifier's Brier skill and reliability.
Features use only the storm's first-day init. Research only; nothing promoted.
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
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
import storm_total_labels as L
import storm_total_models as M
import storm_total_heavy as H

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data/storm_total_labels/labels.csv.gz"
OUT = ROOT / "data/storm_total_profiles"
T2M, T850, Z500, MSLP, PWAT, PR = range(6)
SYNOPTIC = range(10)


def station_block(a, i):
    """Rearrange (fields, members, points) arrays into the 3-field station layout M.features expects."""
    return a[[T2M, T850, PR]][:, :, [i]]


def extra_features(init, leads, i):
    ens = lambda f, p: np.array([init[l][f, :, p].mean() for l in leads])   # ens mean per storm day
    pr = np.array([init[l][PR, :, i] for l in leads]).sum(0)                  # member storm totals
    out = dict(pwat_max_mm=float(ens(PWAT, i).max()), mslp_min_hpa=float(ens(MSLP, i).min() / 100),
               z500_min_gpm=float(ens(Z500, i).min()), precip_member_sd_mm=float(pr.std()),
               mslp_member_sd_hpa=float(np.array([init[l][MSLP, :, i] for l in leads]).min(0).std() / 100))
    for p in SYNOPTIC:
        out[f"syn{p}_mslp_min_hpa"] = float(ens(MSLP, p).min() / 100)
        out[f"syn{p}_z500_min_gpm"] = float(ens(Z500, p).min())
    return out


def build():
    _, core, d1 = L.load_shards(L.ARCH, (24, 72))
    _, ext48, d2 = L.load_shards(L.ARCH48, (48,))
    with gzip.open(LABELS, "rt") as f:
        labels = [r for r in csv.DictReader(f) if r["same_init_features"] == "True"]
    rows, skipped = [], 0
    for r in labels:
        s, e, n, i = dt.date.fromisoformat(r["start_utc"]), dt.date.fromisoformat(r["end_utc"]), int(r["days"]), int(r["point_index"])
        init = {**core.get(s, {}), **ext48.get(s, {})}
        leads = [24 * (k + 1) for k in range(n)]
        if not all(l in init for l in leads):
            skipped += 1
            continue
        base = M.features({s: {l: station_block(init[l], i) for l in leads}}, 0, s, n)
        rows.append(dict(station=r["station"], start=s, end=e, season=L.season(s), split=r["split"],
                         observed_in=float(r["observed_in"]), **base, **extra_features(init, leads, i)))
    for r, k in zip(rows, M.storm_ids(rows)):
        r["storm"] = k
    return rows, skipped, hashlib.sha256((d1 + d2).encode()).hexdigest()


def run(rows, feats, tag):
    X = np.array([[r[k] for k in feats] for r in rows])
    y = np.array([r["observed_in"] for r in rows])
    seasons = np.array([r["season"] for r in rows])
    inside = np.array([r["cold_precip_mm"] >= H.REGIME_MM for r in rows])
    tree, rtree, p, base = np.zeros(len(rows)), np.zeros(len(rows)), np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    for g in sorted(set(seasons)):
        tr, te = seasons != g, seasons == g
        tree[te] = np.maximum(HistGradientBoostingRegressor(**M.TREE).fit(X[tr], y[tr]).predict(X[te]), 0)
        rtr, rte = tr & inside, te & inside
        if rte.any():
            rtree[rte] = np.maximum(HistGradientBoostingRegressor(**M.TREE).fit(X[rtr], y[rtr]).predict(X[rte]), 0)
            yy = y[rtr] >= H.HEAVY_IN
            p[rte] = HistGradientBoostingClassifier(**H.CLF).fit(X[rtr], yy).predict_proba(X[rte])[:, 1]
            base[rte] = yy.mean()
    rtree[~inside] = tree[~inside]
    for k, r in enumerate(rows):
        r[f"tree_{tag}"], r[f"regime_tree_{tag}"] = round(float(tree[k]), 3), round(float(rtree[k]), 3)
        r[f"p_ge4_{tag}"] = None if not np.isfinite(p[k]) else round(float(p[k]), 3)
    return H.reliability(p, y >= H.HEAVY_IN, base), inside


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, skipped, digest = build()
    for r in rows:
        r["physical_10to1"] = round(r["cold_precip_mm"] * 10 / 25.4, 3)
    extra = [k for k in rows[0] if k.startswith(("pwat", "mslp", "z500", "precip_member_sd", "syn"))]
    feature_sets = {"base": list(M.FEATURES), "extended": list(M.FEATURES) + extra}
    rel = {}
    for tag, feats in feature_sets.items():
        rel[tag], inside = run(rows, feats, tag)
    models = ["physical_10to1"] + [f"{m}_{t}" for t in feature_sets for m in ("tree", "regime_tree")]
    rng = np.random.default_rng(0)
    paired = {}
    for m in ("tree", "regime_tree"):
        paired[m] = {c: M.bootstrap_diff(rows, f"{m}_extended", f"{m}_base", lo, hi, rng)
                     for c, lo, hi in (("all", 0, math.inf), ("observed_1_4in", 1, 4), ("observed_ge_4in", 4, math.inf))}
    heavy = {r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  labels_sha256=hashlib.sha256(LABELS.read_bytes()).hexdigest(), archive_snapshot_sha256=digest,
                  method="leave_one_winter_out_paired_feature_sets", station_events=len(rows), skipped_missing_features=skipped,
                  stations=len({r["station"] for r in rows}), storms=len({r["storm"] for r in rows}), storms_with_a_station_ge4in=len(heavy),
                  regime_station_events=int(inside.sum()), feature_sets=feature_sets,
                  ge4_contingency={m: H.contingency(rows, m) for m in models},
                  in_regime={m: H.regime_errors(rows, m, inside) for m in models},
                  all_storms={m: M.metrics(rows, m, 0, math.inf) for m in models},
                  observed_ge4={m: M.metrics(rows, m, 4, math.inf) for m in models},
                  extended_minus_base_storm_weighted_mae=paired, p_ge4_reliability_in_regime=rel,
                  notes=["Negative extended_minus_base = the new fields help (storm-bootstrap 90% interval).",
                         "Same folds and hyperparameters for both feature sets; only predictors differ.",
                         "29 stations only; heavy-storm sample is small. Research only, nothing promoted."])
    with gzip.open(OUT / "predictions.csv.gz", "wt", newline="") as f:
        keys = ["station", "start", "end", "season", "split", "storm", "observed_in", "cold_precip_mm", *models,
                "p_ge4_base", "p_ge4_extended", *extra]
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    print({k: r[k] for k in ("station_events", "skipped_missing_features", "stations", "storms", "storms_with_a_station_ge4in", "regime_station_events")})
    for m, c in r["ge4_contingency"].items():
        print(f"{m:24s} storm {c['storm']} station csi {c['station']['csi']} | regime swMAE {r['in_regime'][m]['storm_weighted_mae_in']} | all swMAE {r['all_storms'][m]['storm_weighted_mae_in']} | obs>=4 swMAE {r['observed_ge4'][m]['storm_weighted_mae_in']} ratio {r['observed_ge4'][m]['ratio_pred_to_truth']}")
    print(json.dumps(r["extended_minus_base_storm_weighted_mae"]))
    for t, v in r["p_ge4_reliability_in_regime"].items():
        print(t, v["brier_skill_score"], [(b["forecast"], b["n"], b["observed_freq"]) for b in v["bins"]])
