"""Vertical-profile GEFS reforecast extension at the station-dense points.

A separate, resumable archive (data/gefs_station_profiles/) at exactly the
141 points of data/gefs_stations (its manifest fingerprint is recorded, and
the points are copied, never re-selected). Existing archives are untouched.

Each shard holds, for one 00Z initialization and five members, instantaneous
values every 12 h through +72 h (two per storm day, so a storm day k is
covered by steps 24k+12 and 24k+24):
  t925 t800 t700 t600   temperature profile (warm nose, dendritic growth zone)
  q700                  700 hPa specific humidity
  w850 w700             vertical velocity (omega, Pa/s; negative = rising)
  pwat                  precipitable water
These are the predictors that plausibly separate heavy snow from busts and
are missing from the historical archives (see ML_ROADMAP.md).

Commands: init (write the manifest), plan, worker, publish; same contract as
gefs_stations.py.
"""
import datetime as dt
import hashlib
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gefs_batch as b
import gefs_stations as S
import regional_archive as src

ROOT = b.ROOT
OUT = ROOT / "data/gefs_station_profiles"
PARENT = ROOT / "data/gefs_stations/manifest.json"
MEMBERS = b.MEMBERS
STEPS = (12, 24, 36, 48, 60, 72)
# name: (file, GRIB variable, level, accepted units, (min, max))
SOURCES = {
    "t925": ("tmp_pres", "TMP", "925 mb", ("K",), (180, 340)),
    "t800": ("tmp_pres", "TMP", "800 mb", ("K",), (180, 340)),
    "t700": ("tmp_pres_abv700mb", "TMP", "700 mb", ("K",), (180, 340)),
    "t600": ("tmp_pres_abv700mb", "TMP", "600 mb", ("K",), (180, 340)),
    "q700": ("spfh_pres_abv700mb", "SPFH", "700 mb", ("kg kg**-1", "kg kg-1", "kg/kg", "1"), (0, 0.05)),
    "w850": ("vvel_pres", "VVEL", "850 mb", ("Pa s**-1", "Pa s-1", "Pa/s"), (-60, 60)),
    "w700": ("vvel_pres_abv700mb", "VVEL", "700 mb", ("Pa s**-1", "Pa s-1", "Pa/s"), (-60, 60)),
    "pwat": ("pwat_eatm", "PWAT", "entire atmosphere (considered as a single layer)", ("kg m**-2", "kg m-2", "mm"), (0, 120)),
}
FIELDS = tuple(SOURCES)
EXPECTED = {(m, s, f) for m in MEMBERS for s in STEPS for f in FIELDS}
DECIMALS = {"q700": 6, "w850": 3, "w700": 3}
CAP = 60
WORKERS = 10
MAX_ATTEMPTS = 3
TIME_GUARD_S = 30 * 60


def build_manifest():
    parent = json.loads(PARENT.read_text())
    m = dict(schema=1, archive="NOAA GEFSv12 reforecast 2000–2019, station profile extension",
             parent_archive="data/gefs_stations", parent_fingerprint=parent["fingerprint"],
             members=list(MEMBERS), steps_hours=list(STEPS), fields=list(FIELDS),
             sources={k: dict(file=v[0], variable=v[1], level=v[2]) for k, v in SOURCES.items()},
             points=parent["points"])
    m["fingerprint"] = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
    return m


def init():
    m = build_manifest()
    if (OUT / "manifest.json").exists():
        if json.loads((OUT / "manifest.json").read_text())["fingerprint"] != m["fingerprint"]:
            raise SystemExit("Existing manifest differs; points/fields are frozen for this archive.")
        print("Manifest already present.")
        return
    b.atomic_json(OUT / "manifest.json", m)
    print("Wrote manifest for", len(m["points"]), "points")


def manifest():
    m = json.loads((OUT / "manifest.json").read_text())
    if hashlib.sha256(json.dumps({k: v for k, v in m.items() if k != "fingerprint"}, sort_keys=True).encode()).hexdigest() != m["fingerprint"]:
        raise ValueError("Manifest fingerprint mismatch")
    if m != build_manifest():
        raise ValueError("Manifest incompatible with extractor or parent archive")
    return m


def path(date):
    return OUT / "shards" / date[:4] / (date + ".json.gz")


def validate(s, m):
    if s.get("schema") != 1 or s.get("fingerprint") != m["fingerprint"] or not 1 <= s.get("attempts", 0) <= MAX_ATTEMPTS:
        raise ValueError("Invalid shard provenance")
    keys = set()
    for r in s["rows"]:
        k = (r["member"], r["step_hours"], r["field"])
        if k not in EXPECTED or k in keys:
            raise ValueError("Unexpected or duplicate feature")
        lo, hi = SOURCES[r["field"]][4]
        if len(r["values"]) != len(m["points"]) or not all(isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi for v in r["values"]):
            raise ValueError(f"Invalid values for {r['field']}")
        keys.add(k)
    if s["core_complete"] != (keys == EXPECTED):
        raise ValueError("Coverage flag mismatch")
    return s


def load(m):
    out = {}
    for p in OUT.glob("shards/*/*.json.gz"):
        s = validate(b.read(p), m)
        if p != path(s["date"]):
            raise ValueError("Shard path mismatch")
        out[s["date"]] = s
    return out


def plan():
    m = manifest()
    old = load(m)
    dates = b.calendar()
    retry = [d for d in dates if d in old and not old[d]["core_complete"] and old[d]["attempts"] < MAX_ATTEMPTS]
    new = [d for d in dates if d not in old]
    queue = (retry[:WORKERS] + new + retry[WORKERS:])[:CAP * WORKERS]
    jobs = [dict(worker=i, dates=",".join(queue[i::WORKERS])) for i in range(WORKERS) if queue[i::WORKERS]]
    Path("gefs-profiles-plan.json").write_text(json.dumps(dict(dates=queue, fingerprint=m["fingerprint"], workers=WORKERS)))
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write("matrix=" + json.dumps({"include": jobs}, separators=(",", ":")) + "\n")
        f.write("has_work=" + ("true" if jobs else "false") + "\n")
    print("Planned", len(queue), "dates;", sum(s["core_complete"] for s in old.values()), "complete of", len(dates), flush=True)


def extract(date, member, points, existing):
    rows, errors = [], []
    by_file = {}
    for name, (file, *_rest) in SOURCES.items():
        by_file.setdefault(file, []).append(name)
    for file, names in by_file.items():
        todo = [(n, s) for n in names for s in STEPS if (member, s, n) not in existing]
        if not todo:
            continue
        try:
            url = src.file_url(date, member, 24, file)
            idx = src.index(url)
        except Exception as e:
            errors.append(dict(member=member, file=file, error=str(e)[:200]))
            continue
        for name, step in todo:
            _, var, level, units, _ = SOURCES[name]
            try:
                match = [r for r in idx if r[2][3] == var and r[2][4] == level and r[2][5].strip() == f"{step} hour fcst"]
                if len(match) != 1:
                    raise ValueError(f"Expected 1 message, got {len(match)}")
                d = S.checked(date, url, match[0], points, step)
                if d["units"] not in units:
                    raise ValueError("Unexpected units " + d["units"])
                rows.append(dict(member=member, step_hours=step, field=name, units=units[0],
                                 values=[round(v, DECIMALS.get(name, 2)) for v in d["values"]]))
            except Exception as e:
                errors.append(dict(member=member, field=name, step=step, error=str(e)[:200]))
    return rows, errors


def run_date(date, m, points, dest):
    old = b.read(path(date)) if path(date).exists() else {}
    if old.get("core_complete") or old.get("attempts", 0) >= MAX_ATTEMPTS:
        return None
    merged = {(r["member"], r["step_hours"], r["field"]): r for r in old.get("rows", [])}
    errors = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        for f in [ex.submit(extract, date, mem, points, dict(merged)) for mem in MEMBERS]:
            rows, err = f.result()
            errors.extend(err)
            for r in rows:
                merged[(r["member"], r["step_hours"], r["field"])] = r
    s = dict(schema=1, date=date, fingerprint=m["fingerprint"], attempts=old.get("attempts", 0) + 1,
             rows=[merged[k] for k in sorted(merged)], errors=errors[:50], core_complete=set(merged) == EXPECTED)
    b.save(dest / (date + ".json.gz"), validate(s, m))
    return s


def worker():
    m = manifest()
    points = [(p["lat"], p["lon"]) for p in m["points"]]
    dates = os.environ["BATCH_DATES"].split(",")
    if len(dates) > CAP or len(set(dates)) != len(dates) or not set(dates) <= set(b.calendar()):
        raise ValueError("Invalid assignment")
    dest = Path("gefs-profiles-output")
    dest.mkdir(exist_ok=True)
    start = time.monotonic()
    for date in dates:
        if time.monotonic() - start > TIME_GUARD_S:
            break
        s = run_date(date, m, points, dest)
        if s:
            print(date, len(s["rows"]), "/", len(EXPECTED), "errors", len(s["errors"]), round(time.monotonic() - start), "s", flush=True)


def publish():
    m = manifest()
    plan = json.loads(Path("gefs-profiles-plan.json").read_text())
    if plan["fingerprint"] != m["fingerprint"]:
        raise ValueError("Plan/manifest mismatch")
    old = load(m)
    received = set()
    for p in Path("gefs-profiles-artifacts").rglob("*.json.gz"):
        s = validate(b.read(p), m)
        date = s["date"]
        if date not in plan["dates"] or date in received or p.name != date + ".json.gz":
            raise ValueError("Invalid worker checkpoint")
        received.add(date)
        prev = old.get(date)
        if prev and prev["attempts"] >= s["attempts"]:
            continue
        if prev and not {(r["member"], r["step_hours"], r["field"]) for r in prev["rows"]} <= {(r["member"], r["step_hours"], r["field"]) for r in s["rows"]}:
            raise ValueError("Checkpoint would lose rows")
        b.save(path(date), s)
    if not received:
        raise ValueError("No checkpoints recovered")
    shards = load(m)
    b.atomic_json(OUT / "progress.json", dict(
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), fingerprint=m["fingerprint"],
        stations=len(m["points"]), complete=sum(s["core_complete"] for s in shards.values()),
        attempted=len(shards), received_this_run=len(received), total_initializations=len(b.calendar()),
        exhausted=sum(not s["core_complete"] and s["attempts"] >= MAX_ATTEMPTS for s in shards.values()),
        note="Station profile extension: t925/t800/t700/t600, q700, w850/w700, pwat every 12 h to +72 h; existing archives untouched."))


if __name__ == "__main__":
    {"init": init, "plan": plan, "worker": worker, "publish": publish}[sys.argv[1]]()
