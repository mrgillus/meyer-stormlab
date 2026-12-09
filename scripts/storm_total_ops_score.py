"""Q11 step (f): score the frozen dual-output model once on the untouched operational test (ML_ROADMAP "Q11 design").

Rows: data/storm_total_ops/labels.csv.gz (combined-scope storm IDs, built before any prediction).
Features: init S, storm_total_ring.with_features unchanged (13 base + 10 vertical) from the operational
shards (ops-data). Station-events with any missing feature are dropped and counted; values outside the
frozen development range are kept and counted per feature.
Model: data/storm_total_frozen/v1, SHA-256 checked, freeze_dual_snowfall.predict unchanged.
Metrics: storm-level heavy flag (any station flag; any station observed >= 4"), CSI vs climatology
(always heavy) and 10:1; storm-weighted MAE on observed >= 4" station-events vs 10:1; season-block
bootstrap 90% intervals, 2,000 draws, seed 11. Pass rules as the design. Writes score.json once.
Secondary: the 75 mi (inner) stations with storms re-clustered within that scope.
"""
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import gzip as gz
from collections import Counter
from pathlib import Path
import joblib
import numpy as np
import freeze_dual_snowfall as F
import storm_total_heavy as H
import storm_total_labels as L
import storm_total_models as M
import storm_total_ops_labels as O
import storm_total_ring as R

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "data/storm_total_frozen/v1"
OUT = ROOT / "data/storm_total_ops/score.json"
BOOT, SEED = 2000, 11


def load_profiles(m):
    prof = {}
    for p in sorted((O.OPS_DATA / "shards").glob("*/*.json.gz")):
        with gz.open(p, "rt") as f:
            s = json.load(f)
        if s.get("fingerprint") != m["fingerprint"]:
            continue
        init = dt.datetime.strptime(s["date"], "%Y%m%d").date()
        prof[init] = {(r["member"], r["step_hours"], r["field"]): np.asarray(r["values"], float)
                      for r in s["profile_rows"] if None not in r["values"]}
    return prof


def storms(rows, key):
    out = {}
    for r in rows:
        s = out.setdefault(r["storm"], dict(season=r["season"], obs=False, flag=False, base=False, err=[], berr=[]))
        y = r["observed_in"]
        s["obs"] |= y >= H.HEAVY_IN
        s["flag"] |= r[key] >= 4.0
        s["base"] |= r["physical_10to1"] >= H.HEAVY_IN
        if y >= H.HEAVY_IN:
            s["err"].append(abs(r["combined"] - y))
            s["berr"].append(abs(r["physical_10to1"] - y))
    return out


def csi(st, which):
    h = sum(s["obs"] and s[which] for s in st)
    m = sum(s["obs"] and not s[which] for s in st)
    f = sum(s[which] and not s["obs"] for s in st)
    return dict(hits=h, misses=m, false_alarms=f, csi=h / (h + m + f) if h + m + f else None)


def heavy_mae(st, k):
    v = [np.mean(s[k]) for s in st if s[k]]
    return float(np.mean(v)) if v else None


def evaluate(rows):
    st = storms(rows, "weighted")
    allst = list(st.values())
    n_heavy = sum(s["obs"] for s in allst)
    clim = dict(csi=n_heavy / len(allst) if allst else None)
    model, base = csi(allst, "flag"), csi(allst, "base")
    mae_m, mae_b = heavy_mae(allst, "err"), heavy_mae(allst, "berr")
    seasons = sorted({s["season"] for s in allst})
    by = {g: [s for s in allst if s["season"] == g] for g in seasons}
    rng = np.random.default_rng(SEED)
    dcsi, dmae = [], []
    for _ in range(BOOT):
        pick = [s for g in rng.choice(seasons, len(seasons)) for s in by[g]]
        a, b = csi(pick, "flag")["csi"], csi(pick, "base")["csi"]
        if a is not None and b is not None:
            dcsi.append(a - b)
        x, y = heavy_mae(pick, "err"), heavy_mae(pick, "berr")
        if x is not None and y is not None:
            dmae.append(x - y)
    ci = lambda d: [round(float(np.percentile(d, 5)), 3), round(float(np.percentile(d, 95)), 3)] if d else None
    c_csi, c_mae = ci(dcsi), ci(dmae)
    checks = {
        "1_at_least_10_heavy_storms": n_heavy >= 10,
        "2_csi_ge_climatology": model["csi"] is not None and clim["csi"] is not None and model["csi"] >= clim["csi"],
        "3_csi_vs_10to1": model["csi"] is not None and base["csi"] is not None and
                          (model["csi"] >= base["csi"] or (c_csi is not None and c_csi[1] >= 0)),
        "4_heavy_mae_vs_10to1": mae_m is not None and mae_b is not None and mae_m <= mae_b and
                                c_mae is not None and c_mae[0] <= 0,
    }
    return dict(station_events=len(rows), storms=len(allst), heavy_storms=n_heavy, seasons=seasons,
                model_heavy_flag=model, ten_to_one_heavy_flag=base, climatology_always_heavy=clim,
                heavy_storm_weighted_mae_in=dict(model=mae_m, ten_to_one=mae_b),
                csi_model_minus_10to1_p05_p95=c_csi, heavy_mae_model_minus_10to1_p05_p95=c_mae,
                bootstrap=dict(kind="season-block", draws=BOOT, seed=SEED, csi_draws_used=len(dcsi),
                               mae_draws_used=len(dmae)),
                checks=checks, passed=all(checks.values()))


def main():
    if OUT.exists():
        raise SystemExit("Already scored once; the score is final.")
    man = json.loads((FROZEN / "manifest.json").read_text())
    blob = (FROZEN / "heads.joblib").read_bytes()
    if hashlib.sha256(blob).hexdigest() != man["artifact_sha256"]:
        raise SystemExit("Frozen bundle SHA-256 mismatch")
    models = joblib.load(FROZEN / "heads.joblib")
    m, core, prov = O.load_ops_core()
    prof = load_profiles(m)
    with gzip.open(O.OUT / "labels.csv.gz", "rt") as f:
        labels = list(csv.DictReader(f))
    rows, dropped, outside = [], Counter(), Counter()
    ranges = man["feature_ranges"]
    for r in labels:
        r = dict(r, point_index=int(r["point_index"]), start=dt.date.fromisoformat(r["start"]),
                 end=dt.date.fromisoformat(r["end"]), days=int(r["days"]), season=int(r["season"]),
                 observed_in=float(r["observed_in"]), storm=int(r["storm"]))
        x = R.with_features(r, core, prof, m["members"], 0)
        if x is None or not all(math.isfinite(x[k]) for k in F.T.FEATS):
            dropped[r["source"]] += 1
            continue
        for k in F.T.FEATS:
            lo, hi = ranges[k]
            outside[k] += not lo <= x[k] <= hi
        p = F.predict(models, x)
        x["combined"], x["weighted"] = p["expected_accumulation_in"], p["heavy_signal_in"]
        rows.append(x)
    inner = [dict(r) for r in rows if r["source"] == "inner"]
    for r, k in zip(inner, M.storm_ids(inner)):
        r["storm"] = k
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), design=__doc__,
                  frozen_artifact_sha256=man["artifact_sha256"], provenance=prov, labels=len(labels),
                  dropped_missing_features=dict(dropped), outside_development_range=dict(outside),
                  primary_combined_540=evaluate(rows), secondary_inner_75mi=evaluate(inner),
                  note="Scored once. A fail keeps heavy snow off the page. Research only; nothing displayed.")
    report["passed"] = report["primary_combined_540"]["passed"]
    OUT.write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "design"}, indent=1, default=str))


if __name__ == "__main__":
    main()
