"""GEFS predictors for the event-watch ML modes (ML_ROADMAP: step-3 design, Q6 pilot scope, hindcast gate).

Two archives, identical fields, points and steps:
  reforecast   GEFSv12 reforecast (noaa-gefs-retrospective), development inits 2006-2019
  operational  operational GEFS (noaa-gefs-pds), untouched test inits 2020-10-01 .. 2025-08-24
00Z inits; Central-time days 1-2 (06-54 h). Points: the GEFS grid points nearest the six step-3 ASOS
stations. Core fields (apcp, tmax, tmin) in the eight 6-hour windows 06-12 .. 48-54 h for members c00 and
p01-p04; other fields for c00 and p01 at 18, 30, 42, 54 h (cloud cover: the 6-hour average ending then).

Every message is fetched with an HTTP byte range from its .idx record and decoded with eccodes
(regional_archive.index/decode). A record that is missing, ambiguous, or fails validation is an error and
the init is marked incomplete; nothing is ever filled. One gzipped JSON shard per init.
Research data only.
"""
from __future__ import annotations
import concurrent.futures as cf
import datetime as dt
import gzip
import hashlib
import json
import math
import sys
import time
from pathlib import Path
import regional_archive as R

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "mode-fields"
REF = "https://noaa-gefs-retrospective.s3.amazonaws.com/GEFSv12/reforecast/"
OPS = "https://noaa-gefs-pds.s3.amazonaws.com/"
POINTS = {"KSTL": (38.752, -90.373), "KSUS": (38.658, -90.656), "KBLV": (38.55, -89.85),
          "KSET": (38.93, -90.433), "KALN": (38.883, -90.05), "KCPS": (38.564, -90.149)}
CORE_MEMBERS = ("c00", "p01", "p02", "p03", "p04")
OTHER_MEMBERS = ("c00", "p01")
WINDOWS = tuple((a, a + 6) for a in range(6, 54, 6))           # 06-12 .. 48-54
TIMES = (18, 30, 42, 54)
# name: (reforecast file, GRIB var, level, operational part, kind, accepted units, (min, max))
FIELDS = {
    "apcp": ("apcp_sfc", "APCP", "surface", "a", "acc", ("kg m**-2",), (0, 500)),
    "tmax": ("tmax_2m", "TMAX", "2 m above ground", "a", "max", ("K",), (200, 335)),
    "tmin": ("tmin_2m", "TMIN", "2 m above ground", "a", "min", ("K",), (200, 335)),
    "cape": ("cape_sfc", "CAPE", "surface", "b", "inst", ("J kg**-1",), (0, 10000)),
    "cin": ("cin_sfc", "CIN", "surface", "b", "inst", ("J kg**-1",), (-2000, 10)),
    "gust": ("gust_sfc", "GUST", "surface", "b", "inst", ("m s**-1",), (0, 90)),
    "spfh2": ("spfh_2m", "SPFH", "2 m above ground", "b", "inst", ("kg kg**-1",), (0, 0.04)),
    "t2m": ("tmp_2m", "TMP", "2 m above ground", "a", "inst", ("K",), (200, 335)),
    "u10": ("ugrd_hgt", "UGRD", "10 m above ground", "a", "inst", ("m s**-1",), (-80, 80)),
    "v10": ("vgrd_hgt", "VGRD", "10 m above ground", "a", "inst", ("m s**-1",), (-80, 80)),
    "mslp": ("pres_msl", "PRES", "mean sea level", "b", "inst", ("Pa",), (90000, 110000)),
    "hlcy": ("hlcy_hgt", "HLCY", "3000-0 m above ground", "b", "inst", ("m**2 s**-2",), (-2000, 3000)),
    "tcdc": ("tcdc_eatm", "TCDC", "entire atmosphere", "a", "ave", ("%",), (0, 100)),
    # eccodes reports HPBL units as "unknown" in both archives; identity comes from the GRIB name/level match
    # and the 0-8000 m bound.
    "hpbl": ("pbl_hgt", "HPBL", "surface", "b", "inst", ("m", "unknown"), (0, 8000)),
    "pwat": ("pwat_eatm", "PWAT", "entire atmosphere (considered as a single layer)", "a", "inst", ("kg m**-2",), (0, 120)),
    "t850": ("tmp_pres", "TMP", "850 mb", "a", "inst", ("K",), (200, 330)),
    "t925": ("tmp_pres", "TMP", "925 mb", "a", "inst", ("K",), (200, 335)),
    "u850": ("ugrd_pres", "UGRD", "850 mb", "a", "inst", ("m s**-1",), (-120, 120)),
    "v850": ("vgrd_pres", "VGRD", "850 mb", "a", "inst", ("m s**-1",), (-120, 120)),
    "u500": ("ugrd_pres_abv700mb", "UGRD", "500 mb", "a", "inst", ("m s**-1",), (-150, 150)),
    "v500": ("vgrd_pres_abv700mb", "VGRD", "500 mb", "a", "inst", ("m s**-1",), (-150, 150)),
}
CORE = ("apcp", "tmax", "tmin")
FINGERPRINT = hashlib.sha256(json.dumps([POINTS, CORE_MEMBERS, OTHER_MEMBERS, WINDOWS, TIMES, FIELDS],
                                        sort_keys=True).encode()).hexdigest()


def wanted():
    """(member, field, end_hour, step label) for one init."""
    out = []
    for f, (_, _, _, _, kind, _, _) in FIELDS.items():
        if f in CORE:
            out += [(m, f, b, f"{a}-{b} hour {kind} fcst") for m in CORE_MEMBERS for a, b in WINDOWS]
        elif kind == "ave":
            out += [(m, f, t, f"{t - 6}-{t} hour ave fcst") for m in OTHER_MEMBERS for t in TIMES]
        else:
            out += [(m, f, t, f"{t} hour fcst") for m in OTHER_MEMBERS for t in TIMES]
    return out


def url_for(archive, date, member, field, hour):
    stamp = date + "00"
    if archive == "reforecast":
        return f"{REF}{date[:4]}/{stamp}/{member}/Days:1-10/{FIELDS[field][0]}_{stamp}_{member}.grib2"
    part = FIELDS[field][3]
    tag = "gec00" if member == "c00" else "ge" + member
    return f"{OPS}gefs.{date}/00/atmos/pgrb2{part}p5/{tag}.t00z.pgrb2{part}.0p50.f{hour:03d}"


def find(index, var, level, step):
    m = [r for r in index if r[2][3] == var and r[2][4] == level and r[2][5] == step]
    if len(m) != 1:
        raise ValueError(f"{len(m)} records for {var}:{level}:{step}")
    return m[0]


def extract(archive, date, workers=10):
    jobs, indexes, errors = wanted(), {}, []
    pts = list(POINTS.values())

    def load(url):
        try:
            indexes[url] = R.index(url)
        except Exception as e:
            indexes[url] = e

    with cf.ThreadPoolExecutor(workers) as ex:                    # each .idx fetched once
        list(ex.map(load, sorted({url_for(archive, date, m, f, h) for m, f, h, _ in jobs})))

    def one(job):
        member, field, hour, step = job
        url = url_for(archive, date, member, field, hour)
        idx = indexes[url]
        if isinstance(idx, Exception):
            raise ValueError("index: " + str(idx)[:150])
        _, var, level, _, _, units, (lo, hi) = FIELDS[field]
        d = R.decode(url, find(idx, var, level, step), pts)
        if (d["data_date"], d["data_time"]) != (int(date), 0) or d["end_step"] != hour:
            raise ValueError(f"wrong date/step {d['data_date']} {d['data_time']} {d['end_step']}")
        if d["units"] not in units:
            raise ValueError("units " + d["units"])
        if not all(math.isfinite(v) and lo <= v <= hi for v in d["values"]):
            raise ValueError("value out of bounds")
        return dict(member=member, field=field, hour=hour, values=[round(v, 6) for v in d["values"]])

    rows = []
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(one, j): j for j in jobs}
        for fu in cf.as_completed(futs):
            j = futs[fu]
            try:
                rows.append(fu.result())
            except Exception as e:
                errors.append(dict(member=j[0], field=j[1], hour=j[2], error=str(e)[:200]))
    rows.sort(key=lambda r: (r["field"], r["member"], r["hour"]))
    return dict(schema=1, archive=archive, init=date, fingerprint=FINGERPRINT, points=list(POINTS),
                expected=len(jobs), rows=rows, errors=errors, complete=not errors and len(rows) == len(jobs))


def inits(archive, year):
    if archive == "reforecast":
        a, b = dt.date(year, 9, 1) if year == 2006 else dt.date(year, 1, 1), dt.date(year, 12, 31)
        if year > 2019:
            return []
    else:
        a, b = max(dt.date(year, 1, 1), dt.date(2020, 10, 1)), min(dt.date(year, 12, 31), dt.date(2025, 8, 24))
    return [(a + dt.timedelta(days=k)).strftime("%Y%m%d") for k in range((b - a).days + 1)]


def run(archive, year, guard_s=5.5 * 3600):
    t0, done, bad = time.time(), 0, 0
    for date in inits(archive, year):
        path = OUT / archive / date[:4] / f"{date}.json.gz"
        if path.exists():
            try:
                old = json.loads(gzip.open(path, "rt").read())
                if old.get("complete") and old.get("fingerprint") == FINGERPRINT:
                    continue                                  # add-only: never redo a complete shard
            except Exception:
                pass
        if time.time() - t0 > guard_s:
            print("time guard reached", flush=True)
            break
        shard = extract(archive, date)
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt") as f:
            json.dump(shard, f, separators=(",", ":"), allow_nan=False)
        done += 1
        bad += not shard["complete"]
        print(date, len(shard["rows"]), shard["expected"], "errors", len(shard["errors"]), flush=True)
    print(f"{archive} {year}: wrote {done} shards, {bad} incomplete, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]))
