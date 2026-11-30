"""Vertical-profile heavy-snow test with more storms: 75 mi stations + 75-150 mi ring.

Labels: the same clock-independent storm-total rules as storm_total_labels
(find_events / label: forecast-selected 1-3 day storms, dry ring of 4 days at
<= 0.25 mm, reports S-1..E+1, trace = 0), applied to
  inner  the 141 stations of data/gefs_stations (+ data/gefs_station_profiles)
  ring   the 399 stations of data/gefs_stations_wide (shards on the data branch
         archive/gefs-stations-wide, checked out at $WIDE_DATA)
One change, decided before any result was seen: the season-edge winters (Jan-Mar
2000 = season 1999, Oct-Dec 2019 = season 2019) are kept instead of being
dropped for lying outside the old train/validation/test split. Leave-one-winter-
out makes the split irrelevant to scoring; it is kept as a column ("edge").

Features, models, hyperparameters, regime, calibration and the one-day-earlier
check are exactly those of storm_total_vertical and storm_total_vertical_checks.
Every station uses only its own nearest GEFS grid point. Storms are re-clustered
(overlapping windows) within each scope. Scopes: inner, ring, combined.
Research only; nothing promoted; probabilities are never displayed.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from collections import Counter
from pathlib import Path
import numpy as np
import storm_total_labels as L
import storm_total_models as M
import storm_total_heavy as H
import storm_total_profiles as P
import storm_total_vertical as V
import storm_total_vertical_checks as C

ROOT = Path(__file__).resolve().parents[1]
WIDE_META = ROOT / "data/gefs_stations_wide"
WIDE_DATA = Path(os.environ.get("WIDE_DATA", ROOT / "wide-data"))
OUT = ROOT / "data/storm_total_ring"
PROFILE_FIELDS = ("t925", "t800", "t700", "t600", "q700", "w700", "w850", "pwat")
MODELS = ["physical_10to1", "tree_base", "regime_tree_base", "tree_vertical", "regime_tree_vertical"]


def load_wide():
    """Core {init: {lead: (3 fields, members, points)}} and profiles {init: {(member, step, field): values}}."""
    m = json.loads((WIDE_META / "manifest.json").read_text())
    if tuple(m["core_fields"]) != L.STATION_FIELDS or tuple(m["members"]) != L.MEMBERS:
        raise ValueError("Unexpected wide archive schema")
    core, prof, digest = {}, {}, hashlib.sha256()
    for p in sorted((WIDE_DATA / "shards").glob("*/*.json.gz")):
        with gzip.open(p, "rt") as f:
            s = json.load(f)
        if s.get("fingerprint") != m["fingerprint"] or not s.get("core_complete"):
            continue
        digest.update(p.read_bytes())
        init = dt.datetime.strptime(s["date"], "%Y%m%d").date()
        look = {(r["member"], r["lead_hours"], r["field"]): r["values"] for r in s["core_rows"]}
        for lead in m["lead_hours"]:
            a = np.array([[look[(mem, lead, f)] for mem in L.MEMBERS] for f in L.STATION_FIELDS], float)
            if np.isfinite(a).all() and (a[2] > -0.001).all():
                core.setdefault(init, {})[lead] = a
        # float64 arrays, not lists: ~3,900 inits x 240 rows x 224 points does not fit in memory as Python floats.
        # A row with any null is left out, so features needing it are treated as missing.
        prof[init] = {(r["member"], r["step_hours"], r["field"]): np.asarray(r["values"], float)
                      for r in s["profile_rows"] if None not in r["values"]}
    return m, core, prof, digest.hexdigest()


def sources():
    """[(name, [(station, point index)], core archive, profiles, members, obs, provenance)]."""
    sm, arch, d1 = L.load_station_archive()
    pm, prof, d2 = V.load_profiles()
    if [p["label"] for p in pm["points"]] != [p["label"] for p in sm["points"]]:
        raise ValueError("Profile and station archives disagree on points")
    inner = [(p["label"], k) for k, p in enumerate(sm["points"])]
    wm, wcore, wprof, d3 = load_wide()
    ring = [(s["id"], s["point_index"]) for s in wm["stations"]]
    return [("inner", inner, arch, prof, pm["members"], L.load_obs_from(V.STATIONS / "observations.csv.gz"),
             dict(archive_snapshot_sha256=d1, profile_snapshot_sha256=d2, complete_inits=len(prof))),
            ("ring", ring, wcore, wprof, wm["members"], L.load_obs_from(WIDE_META / "observations.csv.gz"),
             dict(archive_fingerprint=wm["fingerprint"], snapshot_sha256=d3, complete_inits=len(wprof)))]


def station_labels(name, stations, arch, obs):
    """storm_total_labels selection and label for each station at its own grid point, all seasons."""
    rows, rejected, precip = [], Counter(), {}
    for station, i in stations:
        if i not in precip:
            precip[i] = {d: float(v[24][2, :, i].mean()) for d, v in arch.items() if 24 in v}
        for s, e, ring in L.find_events(precip[i]):
            if L.season(s) != L.season(e):
                rejected["crosses_season"] += 1
                continue
            lab = L.label(obs, station, s, e)
            if lab is None:
                rejected["incomplete_reports"] += 1
                continue
            rows.append(dict(source=name, station=station, point_index=i, start=s, end=e, days=(e - s).days + 1,
                             season=L.season(s), split=L.split(s) or "edge", observed_in=lab[0], trace_days=lab[1],
                             dry_ring_forecast_mm=ring))
    return rows, rejected


def with_features(row, arch, prof, members, offset):
    """Row + base and vertical features from init (start - offset days), or None if anything is missing."""
    s, n, i = row["start"], row["days"], row["point_index"]
    init = s - dt.timedelta(days=offset)
    leads = [24 * (k + 1 + offset) for k in range(n)]
    if init not in prof or not all(l in arch.get(init, {}) for l in leads):
        return None
    shifted = {s: {24 * (k + 1): arch[init][l] for k, l in enumerate(leads)}}
    look = {(m, st - 24 * offset, f): v for (m, st, f), v in prof[init].items()}
    if not all((m, 24 * k + h, f) in look for m in members for k in range(n) for h in (12, 24) for f in PROFILE_FIELDS):
        return None
    out = dict(row, **M.features(shifted, i, s, n))
    out.update(V.vertical_features(look, members, i, n, [np.maximum(shifted[s][24 * (k + 1)][2, :, i], 0).mean()
                                                         for k in range(n)]))
    out["physical_10to1"] = round(out["cold_precip_mm"] * 10 / 25.4, 3)
    return out


def scope_summary(rows):
    heavy = {r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}
    return dict(station_events=len(rows), stations=len({(r["source"], r["station"]) for r in rows}),
                storms=len({r["storm"] for r in rows}), storms_with_a_station_ge4in=len(heavy),
                station_events_ge4in=sum(r["observed_in"] >= H.HEAVY_IN for r in rows),
                regime_station_events=sum(r["cold_precip_mm"] >= H.REGIME_MM for r in rows),
                edge_season_station_events=sum(r["split"] == "edge" for r in rows))


def vertical_test(rows, rng):
    feature_sets = {"base": list(M.FEATURES), "vertical": list(M.FEATURES) + list(V.VERTICAL)}
    rel = {tag: P.run(rows, feats, tag)[0] for tag, feats in feature_sets.items()}
    inside = np.array([r["cold_precip_mm"] >= H.REGIME_MM for r in rows])
    return dict(**scope_summary(rows),
                ge4_contingency={m: H.contingency(rows, m) for m in MODELS},
                in_regime={m: H.regime_errors(rows, m, inside) for m in MODELS},
                all_storms={m: M.metrics(rows, m, 0, math.inf) for m in MODELS},
                observed_ge4={m: M.metrics(rows, m, H.HEAVY_IN, math.inf) for m in MODELS},
                vertical_minus_base_storm_weighted_mae={
                    m: {c: M.bootstrap_diff(rows, f"{m}_vertical", f"{m}_base", lo, hi, rng)
                        for c, lo, hi in (("all", 0, math.inf), ("observed_1_4in", 1, 4), ("observed_ge_4in", 4, math.inf))}
                    for m in ("tree", "regime_tree")},
                p_ge4_reliability_in_regime=rel,
                calibration=C.calibration_check(rows, rng))


def lead_test(rows0, rows1, rng):
    """C.lead_check on identical station-events (storms of 1-2 days) at init S and S-1."""
    key = lambda r: (r["source"], r["station"], r["start"])
    by1 = {key(r): r for r in rows1}
    common = [r for r in rows0 if r["days"] <= 2 and key(r) in by1]
    out = {}
    for off, src in ((0, common), (1, [by1[key(r)] for r in common])):
        rows = [dict(r) for r in src]
        for tag, feats in (("base", list(M.FEATURES)), ("vertical", list(M.FEATURES) + list(V.VERTICAL))):
            P.run(rows, feats, tag)
        X, y, seasons, inside, storms = C.arrays(rows, list(M.FEATURES) + list(V.VERTICAL))
        raw, cal = C.calibrated_oof(X, y, seasons, inside)
        base = C.climatology(y, seasons, inside)
        models = ["physical_10to1", "regime_tree_base", "regime_tree_vertical", "tree_vertical"]
        out[f"init_minus_{off}d"] = dict(
            **scope_summary(rows),
            ge4_contingency={m: H.contingency(rows, m) for m in models},
            observed_ge4={m: M.metrics(rows, m, H.HEAVY_IN, math.inf) for m in models},
            all_storms={m: M.metrics(rows, m, 0, math.inf) for m in models},
            vertical_minus_base_obs_ge4=M.bootstrap_diff(rows, "regime_tree_vertical", "regime_tree_base", H.HEAVY_IN, math.inf, rng),
            p_ge4_raw=C.prob_summary(raw, y, base),
            p_ge4_raw_where_calibrated=C.prob_summary(np.where(np.isfinite(cal), raw, np.nan), y, base),
            p_ge4_calibrated=C.prob_summary(cal, y, base))
    return out


def build():
    labels, feats0, feats1, rejected, provenance = [], [], [], {}, {}
    for name, stations, arch, prof, members, obs, prov in sources():
        rows, rej = station_labels(name, stations, arch, obs)
        labels += rows
        missing = Counter()
        for r in rows:
            a, b = with_features(r, arch, prof, members, 0), with_features(r, arch, prof, members, 1)
            missing["no_features_init_S"] += a is None
            if a is not None:
                feats0.append(a)
            if b is not None:
                feats1.append(b)
        rejected[name] = dict(rej, **missing)
        provenance[name] = dict(prov, stations=len(stations), station_events_labeled=len(rows))
    return labels, feats0, feats1, rejected, provenance


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    labels, feats0, feats1, rejected, provenance = build()
    results, kept = {}, None
    for scope, names in (("inner", {"inner"}), ("ring", {"ring"}), ("combined", {"inner", "ring"})):
        rng = np.random.default_rng(0)
        rows0 = [dict(r) for r in feats0 if r["source"] in names]
        for r, k in zip(rows0, M.storm_ids(rows0)):
            r["storm"] = k
        storm = {(r["source"], r["station"], r["start"]): r["storm"] for r in rows0}
        rows1 = [dict(r, storm=storm[(r["source"], r["station"], r["start"])]) for r in feats1
                 if r["source"] in names and (r["source"], r["station"], r["start"]) in storm]
        results[scope] = dict(init_S=vertical_test(rows0, rng), one_day_earlier=lead_test(rows0, rows1, rng))
        if scope == "combined":
            kept = rows0
    with gzip.open(OUT / "labels.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(labels[0]))
        w.writeheader()
        w.writerows(labels)
    with gzip.open(OUT / "predictions.csv.gz", "wt", newline="") as f:
        keys = ["source", "station", "start", "end", "days", "season", "split", "storm", "observed_in", "cold_precip_mm",
                *MODELS, "p_ge4_base", "p_ge4_vertical", "p_ge4_raw", "p_ge4_calibrated", *V.VERTICAL]
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(kept)
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  label_parameters=dict(wet_mm=L.WET_MM, dry_mm=L.DRY_MM, max_days=L.MAX_DAYS, seasons="all (edge winters kept)"),
                  regime_cold_precip_mm=H.REGIME_MM, feature_sets=dict(base=list(M.FEATURES), vertical=list(V.VERTICAL)),
                  tree_hyperparameters=M.TREE, classifier_hyperparameters=H.CLF, provenance=provenance,
                  rejected=rejected, results=results,
                  notes=["Negative vertical_minus_base = the profile fields help (storm-bootstrap 90% interval).",
                         "Each scope re-clusters storms; ring and inner stations hit by one storm count as one storm in 'combined'.",
                         "Probabilities are model support scored out of fold, never displayed. Research only, nothing promoted."])
    (OUT / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False, default=str) + "\n")
    return report


def show(r):
    print(json.dumps(r["provenance"]), json.dumps(r["rejected"]))
    for scope, v in r["results"].items():
        s = v["init_S"]
        print(f"=== {scope}", {k: s[k] for k in ("station_events", "stations", "storms", "storms_with_a_station_ge4in",
                                               "station_events_ge4in", "regime_station_events", "edge_season_station_events")})
        for m, c in s["ge4_contingency"].items():
            print(f"  {m:22s} storm {c['storm']} | obs>=4 swMAE {s['observed_ge4'][m]['storm_weighted_mae_in']} | all {s['all_storms'][m]['storm_weighted_mae_in']}")
        print("  vert-base", json.dumps(s["vertical_minus_base_storm_weighted_mae"]))
        print("  BSS base/vert", s["p_ge4_reliability_in_regime"]["base"]["brier_skill_score"],
              s["p_ge4_reliability_in_regime"]["vertical"]["brier_skill_score"],
              "| raw/cal", s["calibration"]["raw"]["brier_skill_score"], s["calibration"]["calibrated"]["brier_skill_score"],
              s["calibration"]["calibrated_minus_raw_brier"])
        for lead, w in v["one_day_earlier"].items():
            print(f"  -- {lead}", w["station_events"], w["storms"], w["storms_with_a_station_ge4in"],
                  {m: c["storm"] for m, c in w["ge4_contingency"].items()}, w["vertical_minus_base_obs_ge4"],
                  "BSS raw/cal", w["p_ge4_raw"]["brier_skill_score"], w["p_ge4_calibrated"]["brier_skill_score"])


if __name__ == "__main__":
    show(main())
