"""Q7 live shadow (ML_ROADMAP "Q7 live shadow design" + "step (b)"): frozen v1 on one 00Z operational GEFS init.

Archived, never displayed. For init I (00Z), members gec00, gep01-gep04, 0.5 deg, the 540 stations of the
Q11 manifest (data/gefs_stations_ops), fields as Q11 but extended: core t2m/t850/precip24 at leads 24..168 h,
profiles every 12 h to 120 h. Window series per station: day I+k = ensemble-mean precip24 at lead 24(k+1)
(k = 0..6), plus day I-1 from the previous init's lead-24 file when it exists. storm_total_labels.find_events
on that series; storms starting I+1..I+3 (lead 1-3 days), within one season, kept. Features:
storm_total_ring.with_features(row, arch, prof, members, offset = start - I) unchanged; prediction:
freeze_dual_snowfall.predict unchanged (bundle SHA-256 checked). Any missing message: nothing is written.
Output: $SHADOW_DATA/shadow/YYYY/YYYYMMDD.json.gz, add-only.
"""
import datetime as dt
import gzip
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import joblib
import numpy as np
import freeze_dual_snowfall as F
import gefs_station_profiles as P
import gefs_stations as S
import gefs_stations_ops as G
import storm_total_labels as L
import storm_total_ring as R

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "data/storm_total_frozen/v1"
DATA = Path(os.environ.get("SHADOW_DATA", ROOT / "shadow-data"))
CORE_LEADS = tuple(range(24, 169, 24))
PROF_STEPS = tuple(range(12, 121, 12))
LEAD_DAYS = (1, 2, 3)


def extract_member(date, member, points, index=G.src.index, checked=S.checked):
    """Same messages and checks as gefs_stations_ops.extract, at the extended leads and steps."""
    idx, core, prof = G.Index(date, member, index), {}, {}
    for name, (var, level) in G.CORE.items():
        for lead in CORE_LEADS:
            u, rec = idx.find(lead, var, level, f"{lead} hour fcst")
            d = checked(date, u, rec, points, lead)
            if d["units"] != "K":
                raise ValueError("Unexpected temperature units " + d["units"])
            core[(lead, name)] = d["values"]
    for lead in CORE_LEADS:
        blocks = []
        for end in range(lead - 18, lead + 1, 6):
            u, rec = idx.find(end, "APCP", "surface", f"{end - 6}-{end} hour acc fcst")
            d = checked(date, u, rec, points, end)
            if d["units"] not in ("kg m**-2", "kg m-2", "mm"):
                raise ValueError("Unexpected precipitation units " + d["units"])
            blocks.append(d["values"])
        core[(lead, "precip24")] = [max(0.0, sum(v)) for v in zip(*blocks)]
    for name, (_, var, level, units, _) in P.SOURCES.items():
        for step in PROF_STEPS:
            u, rec = idx.find(step, var, level, f"{step} hour fcst")
            d = checked(date, u, rec, points, step)
            if d["units"] not in units:
                raise ValueError("Unexpected units " + d["units"])
            prof[(member, step, name)] = np.asarray(d["values"], float)
    return core, prof


def assemble(init, per_member):
    """per_member {member: (core, prof)} -> arch {init: {lead: (3, members, points)}}, prof {init: {...}}."""
    arch = {lead: np.array([[per_member[m][0][(lead, f)] for m in L.MEMBERS] for f in L.STATION_FIELDS], float)
            for lead in CORE_LEADS}
    prof = {}
    for m in L.MEMBERS:
        prof.update(per_member[m][1])
    return {init: arch}, {init: prof}


def series(init, arch_init, i, prev_lead24=None):
    s = {init + dt.timedelta(days=k): float(arch_init[24 * (k + 1)][2, :, i].mean()) for k in range(len(CORE_LEADS))}
    if prev_lead24 is not None:
        s[init - dt.timedelta(days=1)] = float(prev_lead24[i])
    return s


def windows(init, P_):
    out = []
    for s, e, ring in L.find_events(P_):
        lead = (s - init).days
        if lead in LEAD_DAYS and L.season(s) == L.season(e):
            out.append((s, e, lead, ring))
    return out


def run(init, points, models, prev_lead24=None, extract=extract_member):
    date = init.strftime("%Y%m%d")
    coords = [(p["lat"], p["lon"]) for p in points]
    with ThreadPoolExecutor(len(L.MEMBERS)) as ex:
        res = dict(zip(L.MEMBERS, ex.map(lambda m: extract(date, m, coords), L.MEMBERS)))
    arch, prof = assemble(init, res)
    rows = []
    for i, p in enumerate(points):
        for s, e, lead, ring in windows(init, series(init, arch[init], i, prev_lead24)):
            row = dict(station=p["label"], scope=p["scope"], point_index=i, start=s, end=e,
                       days=(e - s).days + 1, lead_days=lead, dry_ring_forecast_mm=ring)
            x = R.with_features(row, arch, prof, L.MEMBERS, lead)
            if x is None:
                raise ValueError(f"missing features for {p['label']} {s}")
            out = F.predict(models, x)
            x.update(amount_in=round(out["expected_accumulation_in"], 3), heavy_signal_in=round(out["heavy_signal_in"], 3),
                     heavy_flag=bool(out["heavy_signal_ge4"]))
            rows.append({k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in x.items()})
    lead24 = [round(float(v), 3) for v in arch[init][24][2].mean(0)]
    return rows, lead24


def out_path(init):
    return DATA / "shadow" / f"{init:%Y}" / f"{init:%Y%m%d}.json.gz"


def main():
    init = dt.datetime.strptime(sys.argv[1], "%Y%m%d").date() if len(sys.argv) > 1 else \
        dt.datetime.now(dt.timezone.utc).date()
    path = out_path(init)
    if path.exists():
        print("already archived:", path); return
    man = json.loads((FROZEN / "manifest.json").read_text())
    if hashlib.sha256((FROZEN / "heads.joblib").read_bytes()).hexdigest() != man["artifact_sha256"]:
        raise SystemExit("Frozen bundle SHA-256 mismatch")
    models = joblib.load(FROZEN / "heads.joblib")
    points = G.manifest()["points"]
    prev, prev_path = None, out_path(init - dt.timedelta(days=1))
    if prev_path.exists():
        with gzip.open(prev_path, "rt") as f:
            prev = json.load(f)["lead24_ensemble_mean_mm"]
    rows, lead24 = run(init, points, models, prev)
    rev = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as f:
        json.dump(dict(schema=1, init=init.isoformat() + "T00Z", research_only=True, displayed=False,
                       frozen_artifact_sha256=man["artifact_sha256"], code_revision=rev,
                       used_previous_init_for_day_minus_1=prev is not None, rows=rows,
                       lead24_ensemble_mean_mm=lead24), f)
    print(init, "storm windows:", len(rows), "heavy flags:", sum(r["heavy_flag"] for r in rows))


if __name__ == "__main__":
    main()
