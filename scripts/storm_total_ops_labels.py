"""Q11 step (e): storm windows and storm-total labels for the untouched test (ML_ROADMAP "Q11 design").

Windows: storm_total_ring.station_labels unchanged (storm_total_labels.find_events on each station's own
operational-GEFS 24 h-lead ensemble-mean precipitation; storm_total_labels.label on GHCN reports S-1..E+1,
trace = 0, any missing report drops the station-event). Each station uses its own operational point
(data/gefs_stations_ops manifest order). Storms are clustered by storm_total_models.storm_ids within each
scope (inner, ring, combined), as in development.

Observations: GHCN-Daily SNOW for the 540 stations, Oct-Mar of seasons 2020-2024 (test window 2020-10-01 ..
2025-08-24), with the same quality rules as gefs_stations_wide.parse_station (value >= 0, no quality flag,
measurement flag not P or A). Written once to data/storm_total_ops/observations.csv.gz (add-only).

This script reads no model and makes no prediction. It records label counts before any scoring.
"""
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import regional_archive as src
import storm_total_labels as L
import storm_total_models as M
import storm_total_heavy as H
import storm_total_ring as R

ROOT = Path(__file__).resolve().parents[1]
OPS_META = ROOT / "data/gefs_stations_ops"
OPS_DATA = Path(os.environ.get("OPS_DATA", ROOT / "ops-data"))
OUT = ROOT / "data/storm_total_ops"
GHCN = "https://noaa-ghcn-pds.s3.amazonaws.com/"
FIRST, LAST = dt.date(2020, 10, 1), dt.date(2025, 8, 24)
MONTHS = (1, 2, 3, 10, 11, 12)


def parse_snow(text, ident):
    rows = []
    for line in text.splitlines():
        p = line.split(",")
        if len(p) < 7 or p[0] != ident or p[2] != "SNOW":
            continue
        d = dt.datetime.strptime(p[1], "%Y%m%d").date()
        if not FIRST <= d <= LAST or d.month not in MONTHS:
            continue
        value, mflag, qflag, sflag = int(p[3]), p[4].strip(), p[5].strip(), p[6].strip()
        if value < 0 or qflag or mflag in ("P", "A"):
            continue
        rows.append((ident, d.isoformat(), value, mflag or " ", sflag or " "))
    return rows


def fetch_obs(stations):
    path = OUT / "observations.csv.gz"
    if path.exists():
        raise SystemExit("Test observations exist; they are add-only.")
    obs, errors = [], []
    with ThreadPoolExecutor(16) as ex:
        for ident, f in [(s, ex.submit(lambda i: parse_snow(src.fetch(f"{GHCN}csv/by_station/{i}.csv").text, i), s))
                         for s in stations]:
            try:
                obs.extend(f.result())
            except Exception as e:  # noqa: BLE001
                errors.append(dict(station=ident, error=str(e)[:200]))
    if errors:
        raise SystemExit(f"{len(errors)} stations failed to download; rerun: {errors[:3]}")
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["station", "reported_date", "snow_mm", "measurement_flag", "source_flag"])
        w.writerows(sorted(obs))
    return len(obs)


def load_ops_core():
    """{init: {lead: (3 fields, members, points)}} from complete operational shards only."""
    m = json.loads((OPS_META / "manifest.json").read_text())
    if tuple(m["core_fields"]) != L.STATION_FIELDS or tuple(m["members"]) != L.MEMBERS:
        raise ValueError("Unexpected operational archive schema")
    core, digest, skipped = {}, hashlib.sha256(), 0
    for p in sorted((OPS_DATA / "shards").glob("*/*.json.gz")):
        with gzip.open(p, "rt") as f:
            s = json.load(f)
        if s.get("fingerprint") != m["fingerprint"] or not s.get("core_complete"):
            skipped += 1
            continue
        digest.update(p.read_bytes())
        init = dt.datetime.strptime(s["date"], "%Y%m%d").date()
        look = {(r["member"], r["lead_hours"], r["field"]): r["values"] for r in s["core_rows"]}
        for lead in m["lead_hours"]:
            a = np.array([[look[(mem, lead, f)] for mem in L.MEMBERS] for f in L.STATION_FIELDS], float)
            if np.isfinite(a).all() and (a[2] > -0.001).all():
                core.setdefault(init, {})[lead] = a
    return m, core, dict(manifest_fingerprint=m["fingerprint"], snapshot_sha256=digest.hexdigest(),
                         complete_inits=len(core), skipped_shards=skipped)


def summarize(rows):
    heavy = {r["storm"] for r in rows if r["observed_in"] >= H.HEAVY_IN}
    return dict(station_events=len(rows), stations=len({r["station"] for r in rows}),
                storms=len({r["storm"] for r in rows}), storms_with_a_station_ge4in=len(heavy),
                station_events_ge4in=sum(r["observed_in"] >= H.HEAVY_IN for r in rows),
                by_season=dict(sorted(Counter(r["season"] for r in rows).items())))


def main():
    m, core, prov = load_ops_core()
    pts = m["points"]
    n_obs = fetch_obs([p["label"] for p in pts])
    obs = L.load_obs_from(OUT / "observations.csv.gz")
    rows, rejected = [], Counter()
    for scope in ("inner", "ring"):
        st = [(p["label"], i) for i, p in enumerate(pts) if p["scope"] == scope]
        r, rej = R.station_labels(scope, st, core, obs)
        rows += r
        rejected.update({f"{scope}_{k}": v for k, v in rej.items()})
    out_of_window = [r for r in rows if not FIRST <= r["start"] <= LAST]
    if out_of_window:
        raise SystemExit(f"{len(out_of_window)} windows outside the test window")
    counts = {}
    for scope, names in (("combined", {"inner", "ring"}), ("inner", {"inner"}), ("ring", {"ring"})):
        sub = [dict(r) for r in rows if r["source"] in names]
        for r, k in zip(sub, M.storm_ids(sub)):
            r["storm"] = k
        counts[scope] = summarize(sub)
        if scope == "combined":
            labelled = sub
    with gzip.open(OUT / "labels.csv.gz", "wt", newline="") as f:
        keys = ["source", "station", "point_index", "start", "end", "days", "season", "observed_in", "trace_days",
                "dry_ring_forecast_mm", "storm"]
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in sorted(labelled, key=lambda r: (r["start"], r["source"], r["station"])):
            w.writerow(dict(r, start=r["start"].isoformat(), end=r["end"].isoformat()))
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), design=__doc__,
                  provenance=dict(prov, observation_rows=n_obs, ghcn=GHCN), rejected=dict(rejected),
                  counts=counts, storm_ids_scope="combined (labels.csv.gz)", predictions_made=False)
    (OUT / "label_counts.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps(dict(counts=counts, rejected=dict(rejected), provenance=report["provenance"]), indent=1, default=str))


if __name__ == "__main__":
    main()
