"""Wider station ring (75-150 mi) for more heavy-storm cases.

Heavy-snow evaluation is limited by distinct storms (~25 with a station >= 4"
in data/storm_total_labels_stations). GHCN shows 82 distinct storms with a
>= 4" daily report inside 75 mi and 147 inside 150 mi, so this archive adds
the 75-150 mi ring with the same quality rules, label method and GEFS fields.

One archive holds both field sets already used at the 75 mi stations, for
each 00Z initialization and five members:
  core     t2m, t850, precip24 at +24/+48/+72 h   (as gefs_stations.py)
  profile  t925 t800 t700 t600 q700 w850 w700 pwat every 12 h to +72 h
           (as gefs_station_profiles.py)
Extraction reuses those modules' extract/validate code unchanged.

Points are GEFS grid cells, not stations: values are nearest-gridpoint, so
stations whose nearest point is the same in every source grid share one point
(grouping found from real GRIB messages at select time, not assumed). The
manifest lists every station with its point index.

Storage: manifest, station list and GHCN observations live on main
(data/gefs_stations_wide/). Shards and progress.json are large, so they live
on the data branch `archive/gefs-stations-wide`, checked out at WIDE_DATA
(default ./wide-data). Existing archives are untouched.

Commands: select (writes the frozen manifest; run once), plan, worker, publish.
"""
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gefs_batch as b
import gefs_stations as S
import gefs_station_profiles as P
import regional_archive as src

ROOT = b.ROOT
META = ROOT / "data/gefs_stations_wide"
DATA = Path(os.environ.get("WIDE_DATA", ROOT / "wide-data"))
GHCN = "https://noaa-ghcn-pds.s3.amazonaws.com/"     # official AWS mirror of GHCN-Daily
INNER_MI, OUTER_MI = 75, 150
MIN_USABLE_DAYS = S.MIN_USABLE_DAYS
GRID_PROBE = ("20000105", "c00")
GRID_FILES = {"tmp_2m": ("TMP", "2 m above ground", "24 hour fcst"), "tmp_pres": ("TMP", "850 mb", "24 hour fcst"),
              "apcp_sfc": ("APCP", None, "0-6 hour acc fcst")}
for _file, _var, _level, *_ in P.SOURCES.values():
    GRID_FILES.setdefault(_file, (_var, _level, "24 hour fcst"))
CAP = 50
WORKERS = 10
MAX_ATTEMPTS = 3
TIME_GUARD_S = 30 * 60


# ---------- selection (run once, locally or in Actions) ----------

def parse_station(ident):
    """Cold-season SNOW reports 2000-2019 with the same quality rules as gefs_stations.select."""
    rows = []
    for line in src.fetch(f"{GHCN}csv/by_station/{ident}.csv").text.splitlines():
        p = line.split(",")
        if len(p) < 7 or p[2] != "SNOW":
            continue
        d = dt.datetime.strptime(p[1], "%Y%m%d").date()
        if d.year not in src.YEARS or d.month not in src.MONTHS:
            continue
        value, mflag, qflag, sflag = int(p[3]), p[4].strip(), p[5].strip(), p[6].strip()
        if value < 0 or qflag or mflag in ("P", "A"):
            continue
        rows.append((ident, d.isoformat(), value, mflag or " ", sflag or " "))
    return rows


def grid_keys(stations):
    """Nearest-gridpoint index of every station in every source grid, from real messages."""
    from eccodes import codes_new_from_message, codes_grib_find_nearest, codes_release
    date, member = GRID_PROBE
    keys = {s["id"]: [] for s in stations}
    for file, (var, level, step) in sorted(GRID_FILES.items()):
        url = src.file_url(date, member, 24, file)
        match = [r for r in src.index(url) if r[2][3] == var and (level is None or r[2][4] == level) and r[2][5].strip() == step]
        start, end, _ = match[0]
        raw = src.fetch(url, {"Range": f"bytes={start}-{'' if end is None else end}"}).content
        gid = codes_new_from_message(raw)
        try:
            for s in stations:
                keys[s["id"]].append(int(codes_grib_find_nearest(gid, s["lat"], s["lon"] % 360)[0]["index"]))
        finally:
            codes_release(gid)
    return {k: tuple(v) for k, v in keys.items()}


def select():
    if (META / "manifest.json").exists():
        raise SystemExit("Manifest exists; points are frozen for this archive.")
    inner = {p["label"] for p in json.loads((ROOT / "data/gefs_stations/manifest.json").read_text())["points"]}
    cands = []
    for line in src.fetch(GHCN + "ghcnd-inventory.txt").text.splitlines():
        v = line.split()
        if len(v) != 6 or v[3] != "SNOW" or not v[0].startswith("US") or v[0] in inner:
            continue
        lat, lon = float(v[1]), float(v[2])
        if int(v[5]) < 2001 or int(v[4]) > 2018 or not INNER_MI < src.distance(lat, lon) <= OUTER_MI:
            continue
        cands.append((v[0], lat, lon))
    cands = sorted(set(cands))
    names = {l[:11]: l[41:71].strip() for l in src.fetch(GHCN + "ghcnd-stations.txt").text.splitlines() if len(l) >= 71}
    stations, obs, errors = [], [], []
    with ThreadPoolExecutor(16) as ex:
        for (ident, lat, lon), f in [(c, ex.submit(parse_station, c[0])) for c in cands]:
            try:
                rows = f.result()
            except Exception as e:
                errors.append(dict(station=ident, error=str(e)[:200]))
                continue
            if len(rows) >= MIN_USABLE_DAYS:
                stations.append(dict(id=ident, name=names.get(ident, ident), lat=lat, lon=lon,
                                     distance_miles=round(src.distance(lat, lon), 1), usable_days=len(rows)))
                obs.extend(rows)
    if errors:
        raise SystemExit(f"{len(errors)} stations failed to download; rerun select: {errors[:3]}")
    keys = grid_keys(stations)
    # One point per distinct grid-index tuple; representative = most usable reports, then id (no snow amounts used).
    groups = {}
    for s in sorted(stations, key=lambda s: (-s["usable_days"], s["id"])):
        groups.setdefault(keys[s["id"]], s)
    order = sorted(groups, key=lambda k: groups[k]["id"])
    point_of = {k: i for i, k in enumerate(order)}
    for s in stations:
        s["point_index"] = point_of[keys[s["id"]]]
    stations.sort(key=lambda s: s["id"])
    META.mkdir(parents=True, exist_ok=True)
    with gzip.open(META / "observations.csv.gz", "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["station", "reported_date", "snow_mm", "measurement_flag", "source_flag"])
        w.writerows(sorted(obs))
    (META / "stations.json").write_text(json.dumps(dict(
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), source=GHCN, ring_miles=[INNER_MI, OUTER_MI],
        min_usable_days=MIN_USABLE_DAYS, candidates=len(cands), grid_probe=list(GRID_PROBE),
        grid_files=sorted(GRID_FILES), stations=stations), indent=1) + "\n")
    m = dict(schema=1, archive="NOAA GEFSv12 reforecast 2000–2019, 75–150 mi station ring",
             members=list(S.MEMBERS), lead_hours=list(S.LEADS), core_fields=list(S.FIELDS),
             profile_steps=list(P.STEPS), profile_fields=list(P.FIELDS),
             points=[dict(label=groups[k]["id"], lat=groups[k]["lat"], lon=groups[k]["lon"]) for k in order],
             stations=[dict(id=s["id"], point_index=s["point_index"]) for s in stations])
    m["fingerprint"] = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
    b.atomic_json(META / "manifest.json", m)
    print("Selected", len(stations), "stations on", len(order), "grid points from", len(cands), "candidates", flush=True)


# ---------- archive ----------

def manifest():
    m = json.loads((META / "manifest.json").read_text())
    if hashlib.sha256(json.dumps({k: v for k, v in m.items() if k != "fingerprint"}, sort_keys=True).encode()).hexdigest() != m["fingerprint"]:
        raise ValueError("Manifest fingerprint mismatch")
    if (tuple(m["members"]) != S.MEMBERS or tuple(m["lead_hours"]) != S.LEADS or tuple(m["core_fields"]) != S.FIELDS
            or tuple(m["profile_steps"]) != P.STEPS or tuple(m["profile_fields"]) != P.FIELDS):
        raise ValueError("Manifest incompatible with extractors")
    return m


def path(date):
    return DATA / "shards" / date[:4] / (date + ".json.gz")


def validate(s, m):
    """Each half is checked by its own module's validator; complete = both halves complete."""
    if s.get("schema") != 1 or s.get("fingerprint") != m["fingerprint"] or not 1 <= s.get("attempts", 0) <= MAX_ATTEMPTS:
        raise ValueError("Invalid shard provenance")
    S.validate(dict(schema=1, fingerprint=m["fingerprint"], attempts=s["attempts"], rows=s["core_rows"],
                    core_complete=s["core_ok"]), m)
    P.validate(dict(schema=1, fingerprint=m["fingerprint"], attempts=s["attempts"], rows=s["profile_rows"],
                    core_complete=s["profile_ok"]), m)
    if s["core_complete"] != (s["core_ok"] and s["profile_ok"]):
        raise ValueError("Coverage flag mismatch")
    return s


def summary(s):
    """What plan/publish need from a validated shard, without its values (all shards at once exceed runner memory)."""
    return dict(attempts=s["attempts"], core_complete=s["core_complete"],
                core_keys={(r["member"], r["lead_hours"], r["field"]) for r in s["core_rows"]},
                profile_keys={(r["member"], r["step_hours"], r["field"]) for r in s["profile_rows"]})


def load(m):
    """{date: summary} for every shard, each fully validated and then released."""
    out = {}
    for p in DATA.glob("shards/*/*.json.gz"):
        s = validate(b.read(p), m)
        if p != path(s["date"]):
            raise ValueError("Shard path mismatch")
        out[s["date"]] = summary(s)
    return out


def plan():
    m = manifest()
    old = load(m)
    dates = b.calendar()
    retry = [d for d in dates if d in old and not old[d]["core_complete"] and old[d]["attempts"] < MAX_ATTEMPTS]
    new = [d for d in dates if d not in old]
    queue = (retry[:WORKERS] + new + retry[WORKERS:])[:CAP * WORKERS]
    jobs = [dict(worker=i, dates=",".join(queue[i::WORKERS])) for i in range(WORKERS) if queue[i::WORKERS]]
    Path("gefs-wide-plan.json").write_text(json.dumps(dict(dates=queue, fingerprint=m["fingerprint"], workers=WORKERS)))
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write("matrix=" + json.dumps({"include": jobs}, separators=(",", ":")) + "\n")
        f.write("has_work=" + ("true" if jobs else "false") + "\n")
    print("Planned", len(queue), "dates;", sum(s["core_complete"] for s in old.values()), "complete of", len(dates), flush=True)


def run_date(date, m, points, dest):
    old = b.read(path(date)) if path(date).exists() else {}
    if old.get("core_complete") or old.get("attempts", 0) >= MAX_ATTEMPTS:
        return None
    core = {(r["member"], r["lead_hours"], r["field"]): r for r in old.get("core_rows", [])}
    prof = {(r["member"], r["step_hours"], r["field"]): r for r in old.get("profile_rows", [])}
    errors = []

    def one(mem):
        r1, e1 = S.extract(date, mem, points, dict(core))
        r2, e2 = P.extract(date, mem, points, dict(prof))
        return r1, r2, e1 + e2

    with ThreadPoolExecutor(max_workers=5) as ex:
        for f in [ex.submit(one, mem) for mem in S.MEMBERS]:
            r1, r2, err = f.result()
            errors.extend(err)
            core.update({(r["member"], r["lead_hours"], r["field"]): r for r in r1})
            prof.update({(r["member"], r["step_hours"], r["field"]): r for r in r2})
    core_ok, prof_ok = set(core) == S.EXPECTED, set(prof) == P.EXPECTED
    s = dict(schema=1, date=date, fingerprint=m["fingerprint"], attempts=old.get("attempts", 0) + 1,
             core_rows=[core[k] for k in sorted(core)], profile_rows=[prof[k] for k in sorted(prof)],
             errors=errors[:50], core_ok=core_ok, profile_ok=prof_ok, core_complete=core_ok and prof_ok)
    b.save(dest / (date + ".json.gz"), validate(s, m))
    return s


def worker():
    m = manifest()
    points = [(p["lat"], p["lon"]) for p in m["points"]]
    dates = os.environ["BATCH_DATES"].split(",")
    if len(dates) > CAP or len(set(dates)) != len(dates) or not set(dates) <= set(b.calendar()):
        raise ValueError("Invalid assignment")
    dest = Path("gefs-wide-output")
    dest.mkdir(exist_ok=True)
    start = time.monotonic()
    for date in dates:
        if time.monotonic() - start > TIME_GUARD_S:
            break
        s = run_date(date, m, points, dest)
        if s:
            print(date, len(s["core_rows"]), "+", len(s["profile_rows"]), "/", len(S.EXPECTED) + len(P.EXPECTED),
                  "errors", len(s["errors"]), round(time.monotonic() - start), "s", flush=True)


def publish():
    m = manifest()
    plan = json.loads(Path("gefs-wide-plan.json").read_text())
    if plan["fingerprint"] != m["fingerprint"]:
        raise ValueError("Plan/manifest mismatch")
    old = load(m)
    received = set()
    for p in Path("gefs-wide-artifacts").rglob("*.json.gz"):
        s = validate(b.read(p), m)
        date = s["date"]
        if date not in plan["dates"] or date in received or p.name != date + ".json.gz":
            raise ValueError("Invalid worker checkpoint")
        received.add(date)
        prev = old.get(date)
        if prev and prev["attempts"] >= s["attempts"]:
            continue
        if prev:
            new = summary(s)
            if not (prev["core_keys"] <= new["core_keys"] and prev["profile_keys"] <= new["profile_keys"]):
                raise ValueError("Checkpoint would lose rows")
        b.save(path(date), s)
        old[date] = summary(s)
    if not received:
        raise ValueError("No checkpoints recovered")
    shards = old
    b.atomic_json(DATA / "progress.json", dict(
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), fingerprint=m["fingerprint"],
        points=len(m["points"]), stations=len(m["stations"]),
        complete=sum(s["core_complete"] for s in shards.values()), attempted=len(shards),
        received_this_run=len(received), total_initializations=len(b.calendar()),
        exhausted=sum(not s["core_complete"] and s["attempts"] >= MAX_ATTEMPTS for s in shards.values()),
        note="75–150 mi station ring: core t2m/t850/precip24 + profile fields; shards on archive/gefs-stations-wide."))


if __name__ == "__main__":
    {"select": select, "plan": plan, "worker": worker, "publish": publish}[sys.argv[1]]()
