"""Two follow-ups to the ring evaluation, fixed before any result was seen.

Scored rows: the 75 mi station-events (storm IDs clustered over those rows
only, as in the 'inner' scope). Folds: leave-one-winter-out by season. All
arms use the same features (storm_total_models.FEATURES + profile fields),
tree hyperparameters (M.TREE) and regime split (cold precip >= 5.08 mm) as
storm_total_ring; only the training pool and sample weights change.

  inner     train on 75 mi rows of the other winters (the existing setup)
  combined  train on 75 mi + 75-150 mi ring rows of the other winters
  weighted  as combined, with training sample weight 1 + observed inches
            (one fixed choice, aimed at heavy-storm under-prediction)

Comparisons: combined - inner (does more data help the 75 mi stations?) and
weighted - combined (does tail weighting help heavy storms, and what does it
cost on ordinary storms?). The weighting is also scored on all combined rows.
Metrics: storm-weighted MAE by observed band, pred/truth ratio, storm >= 4"
contingency, storm-bootstrap 90% intervals. Research only; nothing promoted.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
import dual_output as D
import storm_total_heavy as H
import storm_total_models as M
import storm_total_ring as R
import storm_total_vertical as V

OUT = R.OUT / "transfer_report.json"
FEATS = list(M.FEATURES) + list(V.VERTICAL)
BANDS = {"all": (0, math.inf), "observed_1_4in": (1, H.HEAVY_IN), "observed_ge_4in": (H.HEAVY_IN, math.inf)}


def fit_predict(rows, train_ok, score_ok, weight, tag):
    """Leave-one-winter-out regime tree; trains on train_ok rows, writes r[tag] on score_ok rows."""
    X = np.array([[r[k] for k in FEATS] for r in rows])
    y = np.array([r["observed_in"] for r in rows])
    w = 1 + y if weight else np.ones(len(y))
    seasons = np.array([r["season"] for r in rows])
    inside = np.array([r["cold_precip_mm"] >= H.REGIME_MM for r in rows])
    pred = np.full(len(rows), np.nan)
    for g in sorted(set(seasons[score_ok])):
        tr, te = train_ok & (seasons != g), score_ok & (seasons == g)
        model = HistGradientBoostingRegressor(**M.TREE).fit(X[tr], y[tr], sample_weight=w[tr])
        pred[te] = model.predict(X[te])
        rtr, rte = tr & inside, te & inside
        if rte.any():
            pred[rte] = HistGradientBoostingRegressor(**M.TREE).fit(X[rtr], y[rtr], sample_weight=w[rtr]).predict(X[rte])
    for k in np.flatnonzero(score_ok):
        rows[k][tag] = round(float(max(pred[k], 0)), 3)


def summary(rows, keys, pairs, rng):
    return dict(station_events=len(rows), storms=len({r["storm"] for r in rows}),
                storms_with_a_station_ge4in=len({r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}),
                metrics={k: {b: M.metrics(rows, k, *lim) for b, lim in BANDS.items()} for k in keys},
                ge4_contingency={k: H.contingency(rows, k)["storm"] for k in keys},
                differences={f"{a}_minus_{b}": {band: M.bootstrap_diff(rows, a, b, *lim, rng) for band, lim in BANDS.items()}
                             for a, b in pairs})


def main():
    _, feats0, _, _, provenance = R.build()
    rows = [dict(r) for r in feats0]
    inner = np.array([r["source"] == "inner" for r in rows])
    allrows = np.ones(len(rows), bool)
    fit_predict(rows, inner, inner, False, "inner")
    fit_predict(rows, allrows, allrows, False, "combined")
    fit_predict(rows, allrows, allrows, True, "weighted")
    inner_rows = [r for r in rows if r["source"] == "inner"]
    for r, k in zip(inner_rows, M.storm_ids(inner_rows)):
        r["storm"] = k
    all_rows = [dict(r) for r in rows]
    for r, k in zip(all_rows, M.storm_ids(all_rows)):
        r["storm"] = k
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  design=__doc__, features=FEATS, tree_hyperparameters=M.TREE, regime_cold_precip_mm=H.REGIME_MM,
                  provenance=provenance,
                  scored_75mi=summary(inner_rows, ["physical_10to1", "inner", "combined", "weighted"],
                                      [("combined", "inner"), ("weighted", "combined")], np.random.default_rng(0)),
                  scored_all_stations=summary(all_rows, ["physical_10to1", "combined", "weighted"],
                                              [("weighted", "combined")], np.random.default_rng(0)),
                  notes=["Negative a_minus_b = a better (storm-weighted MAE, storm-bootstrap 90% interval).",
                         "Regime-tree predictions (outside the regime: general tree), as regime_tree_vertical in storm_total_ring.",
                         "Research only; nothing promoted."])
    report["dual_output"] = {"scored_75mi": D.summarize(inner_rows),
                             "scored_all_stations": D.summarize(all_rows),
                             "design": "Fixed unweighted accumulation and weighted >=4 inch signal; not calibrated probability."}
    OUT.write_text(json.dumps(report, indent=2, allow_nan=False, default=str) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    for scope in ("scored_75mi", "scored_all_stations"):
        s = r[scope]
        print("==", scope, s["station_events"], s["storms"], s["storms_with_a_station_ge4in"])
        for k, m in s["metrics"].items():
            c = s["ge4_contingency"][k]
            print(f"  {k:15s} storm {c['hits']}/{c['misses']}/{c['false_alarms']} csi {c['csi']} | " +
                  " | ".join(f"{b} {v['storm_weighted_mae_in']} r{v['ratio_pred_to_truth']}" for b, v in m.items() if v))
        for k, d in s["differences"].items():
            print("  ", k, {b: (v["mean_diff_in"], v["p05"], v["p95"]) for b, v in d.items() if v})
