"""Q11 untouched test: operational GEFS at all 540 heavy-snow stations (ML_ROADMAP "Q11 design").

Same fields, members, leads and steps as the development archives (gefs_stations core t2m/t850/precip24 at
+24/+48/+72 h; gefs_station_profiles t925 t800 t700 t600 q700 w850 w700 pwat every 12 h to +72 h; members
c00, p01-p04), read from the operational archive noaa-gefs-pds (pgrb2a/pgrb2b 0.5 deg) for every cold-season
00Z init in the test window 2020-10-01 .. 2025-08-24 (Sep 17 - Mar 31, as the development calendar).

Points: every station at its own coordinates, nearest operational 0.5 deg point (from real GRIB messages,
cached per grid geometry by gefs_stations.decode). Stations: the 141 inner stations (data/gefs_stations) then
the 399 ring stations (data/gefs_stations_wide), in that fixed order. Field check: ML_ROADMAP "Q11 step (c)".

Nothing here reads snowfall observations or any model output. Values are never filled: a missing message is
an error, retried up to MAX_ATTEMPTS, then the init stays incomplete and is excluded downstream.

Shards live on the data branch archive/gefs-stations-ops (checked out at OPS_DATA, default ./ops-data); the
frozen manifest lives on main. Commands: select (writes the manifest; once), plan, worker, publish.
"""
import datetime as dt
import hashlib
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gefs_batch as b
import gefs_stations as S
import gefs_station_profiles as P
import regional_archive as src

ROOT = b.ROOT
META = ROOT / "data/gefs_stations_ops"
DATA = Path(os.environ.get("OPS_DATA", ROOT / "ops-data"))
OPS = "https://noaa-gefs-pds.s3.amazonaws.com/"
FIRST, LAST = dt.date(2020, 10, 1), dt.date(2025, 8, 24)
MEMBER_TAG = {"c00": "gec00", "p01": "gep01", "p02": "gep02", "p03": "gep03", "p04": "gep04"}
CORE = {"t2m": ("TMP", "2 m above ground"), "t850": ("TMP", "850 mb")}
CAP = 50
WORKERS = 10
MAX_ATTEMPTS = 3
TIME_GUARD_S = 30 * 60


def calendar():
    """Cold-season inits in the test window, seasons interleaved in a fixed shuffled order."""
    groups, d = {}, FIRST
    while d <= LAST:
        if d.month in (1, 2, 3, 10, 11, 12) or (d.month == 9 and d.day >= 17):
            groups.setdefault(d.year if d.month >= 9 else d.year - 1, []).append(d.strftime("%Y%m%d"))
        d += dt.timedelta(days=1)
    groups = [groups[k] for k in sorted(groups)]
    for i, g in enumerate(groups):
        random.Random(1100 + i).shuffle(g)
    return [g[i] for i in range(max(map(len, groups))) for g in groups if i < len(g)]


def url(date, member, hour, part):
    return f"{OPS}gefs.{date}/00/atmos/pgrb2{part}p5/{MEMBER_TAG[member]}.t00z.pgrb2{part}.0p50.f{hour:03d}"


def stations():
    inner = json.loads((ROOT / "data/gefs_stations/manifest.json").read_text())["points"]
    ring = json.loads((ROOT / "data/gefs_stations_wide/stations.json").read_text())["stations"]
    return ([dict(id=p["label"], lat=p["lat"], lon=p["lon"], scope="inner") for p in inner]
            + [dict(id=s["id"], lat=s["lat"], lon=s["lon"], scope="ring") for s in ring])


def fingerprint(m):
    return hashlib.sha256(json.dumps({k: v for k, v in m.items() if k != "fingerprint"}, sort_keys=True).encode()).hexdigest()


def select():
    if (META / "manifest.json").exists():
        raise SystemExit("Manifest exists; points are frozen for this archive.")
    st = stations()
    if len(st) != 540 or len({s["id"] for s in st}) != 540:
        raise SystemExit("Expected 540 distinct stations")
    m = dict(schema=1, archive="NOAA GEFS operational (noaa-gefs-pds, 0.5 deg), Q11 untouched test 2020-10-01..2025-08-24",
             members=list(S.MEMBERS), lead_hours=list(S.LEADS), core_fields=list(S.FIELDS),
             profile_steps=list(P.STEPS), profile_fields=list(P.FIELDS), first=FIRST.isoformat(), last=LAST.isoformat(),
             points=[dict(label=s["id"], lat=s["lat"], lon=s["lon"], scope=s["scope"]) for s in st])
    m["fingerprint"] = fingerprint(m)
    META.mkdir(parents=True, exist_ok=True)
    b.atomic_json(META / "manifest.json", m)
    print("Manifest:", len(st), "stations,", len(calendar()), "inits", flush=True)


def manifest():
    m = json.loads((META / "manifest.json").read_text())
    if fingerprint(m) != m["fingerprint"]:
        raise ValueError("Manifest fingerprint mismatch")
    if (tuple(m["members"]) != S.MEMBERS or tuple(m["lead_hours"]) != S.LEADS or tuple(m["core_fields"]) != S.FIELDS
            or tuple(m["profile_steps"]) != P.STEPS or tuple(m["profile_fields"]) != P.FIELDS):
        raise ValueError("Manifest incompatible with extractors")
    return m


class Index:
    """Lazy .idx per (hour, part); a message is looked up in pgrb2a first, then pgrb2b."""

    def __init__(self, date, member, index=src.index):
        self.date, self.member, self._index, self._cache = date, member, index, {}

    def records(self, hour, part):
        k = (hour, part)
        if k not in self._cache:
            self._cache[k] = self._index(url(self.date, self.member, hour, part))
        return self._cache[k]

    def find(self, hour, var, level, step_text):
        for part in ("a", "b"):
            match = [r for r in self.records(hour, part) if r[2][3] == var and (level is None or r[2][4] == level)
                     and r[2][5].strip() == step_text]
            if len(match) > 1:
                raise ValueError(f"{len(match)} messages for {var}:{level}:{step_text}")
            if match:
                return url(self.date, self.member, hour, part), match[0]
        raise ValueError(f"No message for {var}:{level}:{step_text}")


def extract(date, member, points, core_done, prof_done, index=src.index, checked=S.checked):
    """Rows in the exact gefs_stations / gefs_station_profiles row formats."""
    idx, core, prof, errors = Index(date, member, index), [], [], []
    for name, (var, level) in CORE.items():
        for lead in S.LEADS:
            if (member, lead, name) in core_done:
                continue
            try:
                u, rec = idx.find(lead, var, level, f"{lead} hour fcst")
                d = checked(date, u, rec, points, lead)
                if d["units"] != "K":
                    raise ValueError("Unexpected temperature units " + d["units"])
                core.append(dict(member=member, lead_hours=lead, field=name, units="K",
                                 values=[round(v, S.DECIMALS) for v in d["values"]]))
            except Exception as e:  # noqa: BLE001 - recorded, retried, never filled
                errors.append(dict(member=member, field=name, lead=lead, error=str(e)[:200]))
    for lead in S.LEADS:
        if (member, lead, "precip24") in core_done:
            continue
        try:
            blocks = []
            for end in range(lead - 18, lead + 1, 6):
                u, rec = idx.find(end, "APCP", "surface", f"{end - 6}-{end} hour acc fcst")
                d = checked(date, u, rec, points, end)
                if d["units"] not in ("kg m**-2", "kg m-2", "mm"):
                    raise ValueError("Unexpected precipitation units " + d["units"])
                blocks.append(d["values"])
            core.append(dict(member=member, lead_hours=lead, field="precip24", units="mm water equivalent",
                             values=[round(max(0.0, sum(v)), S.DECIMALS) if sum(v) > -0.001 else sum(v) for v in zip(*blocks)]))
        except Exception as e:  # noqa: BLE001
            errors.append(dict(member=member, field="precip24", lead=lead, error=str(e)[:200]))
    for name, (_, var, level, units, _) in P.SOURCES.items():
        for step in P.STEPS:
            if (member, step, name) in prof_done:
                continue
            try:
                u, rec = idx.find(step, var, level, f"{step} hour fcst")
                d = checked(date, u, rec, points, step)
                if d["units"] not in units:
                    raise ValueError("Unexpected units " + d["units"])
                prof.append(dict(member=member, step_hours=step, field=name, units=units[0],
                                 values=[round(v, P.DECIMALS.get(name, 2)) for v in d["values"]]))
            except Exception as e:  # noqa: BLE001
                errors.append(dict(member=member, field=name, step=step, error=str(e)[:200]))
    return core, prof, errors


def path(date):
    return DATA / "shards" / date[:4] / (date + ".json.gz")


def validate(s, m):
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
    return dict(attempts=s["attempts"], core_complete=s["core_complete"],
                core_keys={(r["member"], r["lead_hours"], r["field"]) for r in s["core_rows"]},
                profile_keys={(r["member"], r["step_hours"], r["field"]) for r in s["profile_rows"]})


def load(m):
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
    dates = calendar()
    retry = [d for d in dates if d in old and not old[d]["core_complete"] and old[d]["attempts"] < MAX_ATTEMPTS]
    new = [d for d in dates if d not in old]
    queue = (retry[:WORKERS] + new + retry[WORKERS:])[:CAP * WORKERS]
    jobs = [dict(worker=i, dates=",".join(queue[i::WORKERS])) for i in range(WORKERS) if queue[i::WORKERS]]
    Path("gefs-ops-plan.json").write_text(json.dumps(dict(dates=queue, fingerprint=m["fingerprint"], workers=WORKERS)))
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
    with ThreadPoolExecutor(max_workers=5) as ex:
        for f in [ex.submit(extract, date, mem, points, set(core), set(prof)) for mem in S.MEMBERS]:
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
    if len(dates) > CAP or len(set(dates)) != len(dates) or not set(dates) <= set(calendar()):
        raise ValueError("Invalid assignment")
    dest = Path("gefs-ops-output")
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
    plan_ = json.loads(Path("gefs-ops-plan.json").read_text())
    if plan_["fingerprint"] != m["fingerprint"]:
        raise ValueError("Plan/manifest mismatch")
    old = load(m)
    received = set()
    for p in Path("gefs-ops-artifacts").rglob("*.json.gz"):
        s = validate(b.read(p), m)
        date = s["date"]
        if date not in plan_["dates"] or date in received or p.name != date + ".json.gz":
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
    b.atomic_json(DATA / "progress.json", dict(
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), fingerprint=m["fingerprint"],
        points=len(m["points"]), complete=sum(s["core_complete"] for s in old.values()), attempted=len(old),
        received_this_run=len(received), total_initializations=len(calendar()),
        exhausted=sum(not s["core_complete"] and s["attempts"] >= MAX_ATTEMPTS for s in old.values()),
        note="Q11 operational test inputs: core + profile fields at 540 stations; shards on archive/gefs-stations-ops."))


if __name__ == "__main__":
    {"select": select, "plan": plan, "worker": worker, "publish": publish}[sys.argv[1]]()
