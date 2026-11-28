"""Heavy-snow regime models for storm totals, leave-one-winter-out.

Context (storm_total_models): trained models shrink heavy storms to ~1/3 of
observed, while the 10:1 baseline looks unbiased on storms that turned out
heavy. Conditioning on the OUTCOME flatters over-forecasting: among storms the
forecast itself flags as heavy, 10:1 over-forecasts by ~2.5x. A fair test
therefore scores both sides: misses (observed >= 4") and false alarms
(forecast >= 4" that did not verify).

Regime: forecast ensemble-mean cold precip >= REGIME_MM (0.2" water, 2" at
10:1), a forecast-only condition. Inside it, models are fit only on regime
storms from the other winters, so they learn heavy-setup behaviour instead of
being pulled toward the many light storms. Outside it, the general tree is used.

  regime_ratio   non-negative cold/marginal precip blend, fit in regime
  regime_tree    gradient boosting fit in regime (same fixed hyperparameters)
  p_ge4          gradient-boosted classifier, P(station total >= 4") in regime.
                 Research only; evaluated for reliability, never displayed.

Inputs: data/storm_total_models/predictions.csv.gz (features + out-of-fold
general predictions). Hyperparameters fixed in advance. Nothing promoted.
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
import storm_total_models as M

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/storm_total_models/predictions.csv.gz"
OUT = ROOT / "data/storm_total_heavy"
REGIME_MM = 5.08
SENSITIVITY_MM = (10.16,)
HEAVY_IN = 4.0
CLF = dict(max_iter=200, learning_rate=0.05, max_depth=3, min_samples_leaf=20, l2_regularization=1.0, random_state=0)
BASE = ("physical_10to1", "corrected", "tree")


def load():
    with gzip.open(SRC, "rt") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("observed_in", *BASE, *M.FEATURES):
            r[k] = float(r[k])
        r["season"], r["storm"] = int(r["season"]), int(r["storm"])
    return rows


def fit_regime(rows, regime_mm):
    """Out-of-fold regime predictions; hybrid = regime model inside the regime, general tree outside."""
    X = np.array([[r[k] for k in M.FEATURES] for r in rows])
    y = np.array([r["observed_in"] for r in rows])
    seasons = np.array([r["season"] for r in rows])
    inside = X[:, M.FEATURES.index("cold_precip_mm")] >= regime_mm
    out = {k: np.array([r["tree"] for r in rows]) for k in ("regime_ratio", "regime_tree")}
    p = np.full(len(rows), np.nan)
    base_rate = np.full(len(rows), np.nan)
    coefs = {}
    for g in sorted(set(seasons)):
        tr, te = (seasons != g) & inside, (seasons == g) & inside
        if not te.any():
            continue
        coef = M.fit_corrected(X[tr], y[tr])
        coefs[int(g)] = [round(float(c), 3) for c in coef]
        out["regime_ratio"][te] = M.predict_corrected(coef, X[te])
        out["regime_tree"][te] = np.maximum(HistGradientBoostingRegressor(**M.TREE).fit(X[tr], y[tr]).predict(X[te]), 0)
        yy = y[tr] >= HEAVY_IN
        p[te] = HistGradientBoostingClassifier(**CLF).fit(X[tr], yy).predict_proba(X[te])[:, 1]
        base_rate[te] = yy.mean()
    return out, p, base_rate, inside, coefs


def contingency(rows, key, inside=None):
    """Station-level and storm-level >= 4" hits / misses / false alarms."""
    h = m = f = 0
    storms = {}
    for k, r in enumerate(rows):
        if inside is not None and not inside[k]:
            continue
        fo, ob = r[key] >= HEAVY_IN, r["observed_in"] >= HEAVY_IN
        h += fo and ob
        m += ob and not fo
        f += fo and not ob
        s = storms.setdefault(r["storm"], [False, False])
        s[0] |= fo
        s[1] |= ob
    sh = sum(a and b for a, b in storms.values())
    sm = sum(b and not a for a, b in storms.values())
    sf = sum(a and not b for a, b in storms.values())
    def scores(h, m, f):
        return dict(hits=h, misses=m, false_alarms=f, pod=round(h / (h + m), 3) if h + m else None,
                    far=round(f / (h + f), 3) if h + f else None, csi=round(h / (h + m + f), 3) if h + m + f else None)
    return dict(station=scores(h, m, f), storm=scores(sh, sm, sf))


def regime_errors(rows, key, inside):
    rr = [r for k, r in enumerate(rows) if inside[k]]
    err = np.array([r[key] - r["observed_in"] for r in rr])
    storms = {}
    for r, e in zip(rr, err):
        storms.setdefault(r["storm"], []).append(e)
    return dict(n=len(rr), storms=len(storms), mae_in=round(float(np.abs(err).mean()), 3), bias_in=round(float(err.mean()), 3),
                storm_weighted_mae_in=round(float(np.mean([np.mean(np.abs(v)) for v in storms.values()])), 3),
                ratio_pred_to_truth=round(float(sum(r[key] for r in rr) / sum(r["observed_in"] for r in rr)), 3))


def reliability(p, y, base):
    ok = np.isfinite(p)
    p, y, base = p[ok], y[ok].astype(float), base[ok]
    brier, ref = float(np.mean((p - y) ** 2)), float(np.mean((base - y) ** 2))
    bins = []
    for lo, hi in ((0, .1), (.1, .25), (.25, .5), (.5, .75), (.75, 1.01)):
        k = (p >= lo) & (p < hi)
        if k.any():
            bins.append(dict(forecast=f"{lo:.0%}-{min(hi, 1):.0%}", n=int(k.sum()), mean_forecast=round(float(p[k].mean()), 3),
                             observed_freq=round(float(y[k].mean()), 3)))
    return dict(n=int(ok.sum()), event_rate=round(float(y.mean()), 3), brier=round(brier, 4),
                brier_climatology=round(ref, 4), brier_skill_score=round(1 - brier / ref, 3), bins=bins)


def evaluate(rows, regime_mm, rng):
    preds, p, base_rate, inside, coefs = fit_regime(rows, regime_mm)
    for k, r in enumerate(rows):
        for name, v in preds.items():
            r[name] = round(float(v[k]), 3)
        r["p_ge4"] = None if not np.isfinite(p[k]) else round(float(p[k]), 3)
    models = (*BASE, "regime_ratio", "regime_tree")
    y = np.array([r["observed_in"] >= HEAVY_IN for r in rows])
    heavy_storms = {r["storm"] for r in rows if r["observed_in"] >= HEAVY_IN}
    return dict(
        regime_cold_precip_mm=regime_mm, regime_station_events=int(inside.sum()),
        regime_storms=len({rows[k]["storm"] for k in np.flatnonzero(inside)}),
        heavy_storms_with_a_station_in_regime=len({rows[k]["storm"] for k in np.flatnonzero(inside) if rows[k]["observed_in"] >= HEAVY_IN}),
        heavy_storms_total=len(heavy_storms),
        in_regime={m: regime_errors(rows, m, inside) for m in models},
        ge4_contingency_all_storms={m: contingency(rows, m) for m in models},
        observed_ge4_metrics={m: M.metrics(rows, m, HEAVY_IN, math.inf) for m in models},
        observed_ge4_vs_physical={m: M.bootstrap_diff(rows, m, "physical_10to1", HEAVY_IN, math.inf, rng) for m in models[1:]},
        p_ge4_reliability_in_regime=reliability(p, y, base_rate),
        regime_ratio_coefficients_by_held_out_winter=coefs)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = load()
    rng = np.random.default_rng(0)
    sens = {f"{mm:g}mm": evaluate([dict(r) for r in rows], mm, rng) for mm in SENSITIVITY_MM}
    primary = evaluate(rows, REGIME_MM, rng)
    keys = ["station", "start", "end", "season", "split", "storm", "observed_in", "cold_precip_mm", *BASE,
            "regime_ratio", "regime_tree", "p_ge4"]
    with gzip.open(OUT / "predictions.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  source=str(SRC.relative_to(ROOT)), source_sha256=hashlib.sha256(SRC.read_bytes()).hexdigest(),
                  method="leave_one_winter_out", heavy_threshold_in=HEAVY_IN, classifier_hyperparameters=CLF,
                  tree_hyperparameters=M.TREE, primary=primary, sensitivity=sens,
                  notes=["Regime is a forecast-only condition; threshold set to 0.2 in water (2 in at 10:1), with 0.4 in shown as sensitivity.",
                         "Outside the regime every hybrid uses the general tree, so differences come only from regime storms.",
                         "Contingency 'storm' level: a storm is forecast heavy if any station's forecast is >= 4 in, observed heavy if any station observed >= 4 in.",
                         "p_ge4 is a research probability evaluated out of fold; it is not shown on the site and not a promoted product.",
                         "Station point totals, one init per storm. Nothing promoted."])
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    for name, res in [("primary", r["primary"]), *r["sensitivity"].items()]:
        print("==", name, {k: res[k] for k in ("regime_cold_precip_mm", "regime_station_events", "regime_storms", "heavy_storms_with_a_station_in_regime", "heavy_storms_total")})
        for m, v in res["in_regime"].items():
            c = res["ge4_contingency_all_storms"][m]
            o = res["observed_ge4_metrics"][m]
            print(f"{m:15s} regime swMAE {v['storm_weighted_mae_in']:.2f} ratio {v['ratio_pred_to_truth']:.2f} | >=4 station {c['station']} | storm {c['storm']} | obs>=4 swMAE {o['storm_weighted_mae_in']:.2f} ratio {o['ratio_pred_to_truth']:.2f}")
        print("vs physical obs>=4", json.dumps(res["observed_ge4_vs_physical"]))
        print("p_ge4", json.dumps(res["p_ge4_reliability_in_regime"]))
