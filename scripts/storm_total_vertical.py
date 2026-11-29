"""Do vertical-profile fields separate heavy snow from busts? (141-station labels)

Paired test, same design as storm_total_profiles but on the station-dense
labels with the new profile archive (data/gefs_station_profiles):
  base      the 13 storm_total_models features
  vertical  base + profile summaries at the station's own grid point
Same leave-one-winter-out folds, same fixed hyperparameters (M.TREE, H.CLF),
same forecast-only regime; only the predictors differ. Both feature sets are
scored on the identical subset of station-events whose init has a complete
profile shard. Features were fixed before any result was seen:

  storm day k uses steps 24k+12 and 24k+24 of the storm's first-day init;
  precip weights are the ensemble-mean 24 h precip of that day (both steps).
  warm_layer_max_c   max over steps of ens-mean max(t925, t800, t700)  (warm nose)
  warm_layer_pw_c    precip-weighted ens-mean max(t925, t800, t700)
  warm_member_share  precip-weighted share of member-steps with that layer > 0 C
  t925_pw_c t700_pw_c t600_pw_c   precip-weighted ens-mean temperatures
  q700_max_gkg       max ens-mean 700 hPa specific humidity (g/kg)
  w700_min w850_min  min ens-mean omega (Pa/s; more negative = stronger ascent)
  pwat_max_mm        max ens-mean precipitable water
Research only; nothing promoted.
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
import storm_total_labels as L
import storm_total_models as M
import storm_total_heavy as H
import storm_total_profiles as P

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/storm_total_models/predictions.csv.gz"
PROF = ROOT / "data/gefs_station_profiles"
STATIONS = ROOT / "data/gefs_stations"
OUT = ROOT / "data/storm_total_vertical"
VERTICAL = ("warm_layer_max_c", "warm_layer_pw_c", "warm_member_share", "t925_pw_c", "t700_pw_c", "t600_pw_c",
            "q700_max_gkg", "w700_min", "w850_min", "pwat_max_mm")


def load_profiles():
    """{init date: {(member, step, field): values}} for complete, fingerprint-matching shards."""
    m = json.loads((PROF / "manifest.json").read_text())
    if m["parent_fingerprint"] != json.loads((STATIONS / "manifest.json").read_text())["fingerprint"]:
        raise ValueError("Profile archive does not match the station archive")
    out, digest = {}, hashlib.sha256()
    for p in sorted((PROF / "shards").glob("*/*.json.gz")):
        with gzip.open(p, "rt") as f:
            s = json.load(f)
        if s.get("fingerprint") != m["fingerprint"] or not s.get("core_complete"):
            continue
        digest.update(p.read_bytes())
        out[dt.datetime.strptime(s["date"], "%Y%m%d").date()] = {
            (r["member"], r["step_hours"], r["field"]): r["values"] for r in s["rows"]}
    return m, out, digest.hexdigest()


def vertical_features(look, members, i, days, day_precip):
    """day_precip: ensemble-mean 24 h precip (mm) per storm day, used as weights."""
    steps = [24 * k + h for k in range(days) for h in (12, 24)]
    w = np.repeat(np.maximum(np.asarray(day_precip, float), 0), 2)
    a = lambda f: np.array([[look[(mem, s, f)][i] for mem in members] for s in steps])   # (steps, members)
    warm = np.maximum(np.maximum(a("t925"), a("t800")), a("t700")) - 273.15
    pw = lambda x: float((x.mean(1) * w).sum() / w.sum()) if w.sum() > 0 else float(x.mean())
    return dict(warm_layer_max_c=float(warm.mean(1).max()), warm_layer_pw_c=pw(warm),
                warm_member_share=pw((warm > 0).astype(float)),
                t925_pw_c=pw(a("t925") - 273.15), t700_pw_c=pw(a("t700") - 273.15), t600_pw_c=pw(a("t600") - 273.15),
                q700_max_gkg=float(a("q700").mean(1).max() * 1000), w700_min=float(a("w700").mean(1).min()),
                w850_min=float(a("w850").mean(1).min()), pwat_max_mm=float(a("pwat").mean(1).max()))


def build():
    pm, prof, digest = load_profiles()
    index = {p["label"]: k for k, p in enumerate(pm["points"])}
    _, arch, _ = L.load_station_archive()
    with gzip.open(SRC, "rt") as f:
        src = list(csv.DictReader(f))
    rows, skipped = [], 0
    for r in src:
        s, n, i = dt.date.fromisoformat(r["start"]), int(float(r["days"])), index[r["station"]]
        look = prof.get(s)
        if look is None:
            skipped += 1
            continue
        day_precip = [np.maximum(arch[s][24 * (k + 1)][2, :, i], 0).mean() for k in range(n)]
        row = dict(station=r["station"], start=s, end=dt.date.fromisoformat(r["end"]), season=int(r["season"]),
                   split=r["split"], storm=int(r["storm"]), observed_in=float(r["observed_in"]),
                   **{k: float(r[k]) for k in M.FEATURES})
        row.update(vertical_features(look, pm["members"], i, n, day_precip))
        rows.append(row)
    return rows, skipped, digest, len(prof)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, skipped, digest, inits = build()
    for r in rows:
        r["physical_10to1"] = round(r["cold_precip_mm"] * 10 / 25.4, 3)
    feature_sets = {"base": list(M.FEATURES), "vertical": list(M.FEATURES) + list(VERTICAL)}
    rel = {}
    for tag, feats in feature_sets.items():
        rel[tag], inside = P.run(rows, feats, tag)
    models = ["physical_10to1"] + [f"{m}_{t}" for t in feature_sets for m in ("tree", "regime_tree")]
    rng = np.random.default_rng(0)
    paired = {m: {c: M.bootstrap_diff(rows, f"{m}_vertical", f"{m}_base", lo, hi, rng)
                  for c, lo, hi in (("all", 0, math.inf), ("observed_1_4in", 1, 4), ("observed_ge_4in", 4, math.inf))}
              for m in ("tree", "regime_tree")}
    heavy = {r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  source=str(SRC.relative_to(ROOT)), source_sha256=hashlib.sha256(SRC.read_bytes()).hexdigest(),
                  profile_snapshot_sha256=digest, profile_inits_complete=inits,
                  method="leave_one_winter_out_paired_feature_sets", station_events=len(rows),
                  skipped_no_profile_shard=skipped, stations=len({r["station"] for r in rows}),
                  storms=len({r["storm"] for r in rows}), storms_with_a_station_ge4in=len(heavy),
                  regime_station_events=int(inside.sum()), feature_sets=feature_sets,
                  tree_hyperparameters=M.TREE, classifier_hyperparameters=H.CLF,
                  ge4_contingency={m: H.contingency(rows, m) for m in models},
                  in_regime={m: H.regime_errors(rows, m, inside) for m in models},
                  all_storms={m: M.metrics(rows, m, 0, math.inf) for m in models},
                  observed_ge4={m: M.metrics(rows, m, 4, math.inf) for m in models},
                  vertical_minus_base_storm_weighted_mae=paired, p_ge4_reliability_in_regime=rel,
                  notes=["Negative vertical_minus_base = the profile fields help (storm-bootstrap 90% interval).",
                         "Same folds, hyperparameters and station-events for both feature sets; only predictors differ.",
                         "Profile features fixed before evaluation (see script docstring). Research only, nothing promoted."])
    with gzip.open(OUT / "predictions.csv.gz", "wt", newline="") as f:
        keys = ["station", "start", "end", "season", "split", "storm", "observed_in", "cold_precip_mm", *models,
                "p_ge4_base", "p_ge4_vertical", *VERTICAL]
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    r = main()
    print({k: r[k] for k in ("profile_inits_complete", "station_events", "skipped_no_profile_shard", "stations", "storms",
                             "storms_with_a_station_ge4in", "regime_station_events")})
    for m, c in r["ge4_contingency"].items():
        print(f"{m:22s} storm {c['storm']} | regime swMAE {r['in_regime'][m]['storm_weighted_mae_in']} ratio {r['in_regime'][m]['ratio_pred_to_truth']} | all swMAE {r['all_storms'][m]['storm_weighted_mae_in']}")
    print(json.dumps(r["vertical_minus_base_storm_weighted_mae"]))
    for t, v in r["p_ge4_reliability_in_regime"].items():
        print(t, v["brier_skill_score"], [(b["forecast"], b["n"], b["observed_freq"]) for b in v["bins"]])
