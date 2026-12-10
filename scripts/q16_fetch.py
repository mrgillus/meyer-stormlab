"""Q16 step 2: pull archived model forecasts and GHCN reports for the scoring stations (no scoring here).

Stations: the inner GHCN stations (data/gefs_stations manifest) within 60 km of downtown St. Louis
(ML_ROADMAP "Q16 step 2"). Forecasts: Open-Meteo Previous Runs, hourly precipitation, 2 m temperature and
snowfall at previous_day 1/3/5, models cmc_gem_gdps, icon_global, ncep_gfs_global, ecmwf_ifs025, UTC.
Observations: GHCN-Daily PRCP and SNOW rows (all flags kept, raw; quality rules are applied when scoring).
Files are add-only under $Q16_DATA (data branch archive/q16-data); an existing file is never rewritten,
so a run cut off by time or rate limits resumes where it stopped.
"""
import gzip
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("Q16_DATA", ROOT / "q16-data"))
STL = (38.6270, -90.1994)
RADIUS_KM = 60
MODELS = ("cmc_gem_gdps", "icon_global", "ncep_gfs_global", "ecmwf_ifs025")
VARS = ("precipitation", "temperature_2m", "snowfall")
LEADS = (1, 3, 5)
PERIODS = (("2024-02-01", "2024-03-31"), ("2024-10-01", "2025-03-31"),
           ("2025-10-01", "2026-03-31"), ("2026-10-01", "2026-12-07"))
CHUNK = 13
UA = "StormLabResearch/1.0 noncommercial weather research"
GHCN = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/"


def km(a, b, c, d):
    r = math.radians
    h = math.sin(r(c - a) / 2) ** 2 + math.cos(r(a)) * math.cos(r(c)) * math.sin(r(d - b) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def stations():
    pts = json.loads((ROOT / "data/gefs_stations/manifest.json").read_text())["points"]
    return [p for p in pts if km(*STL, p["lat"], p["lon"]) <= RADIUS_KM]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump(obj, f)
    tmp.rename(path)


def forecasts(st, deadline):
    hourly = ",".join(f"{v}_previous_day{d}" for v in VARS for d in LEADS)
    for model in MODELS:
        for a, b in PERIODS:
            for k in range(0, len(st), CHUNK):
                part = st[k:k + CHUNK]
                path = DATA / "forecasts" / model / f"{a}_{k // CHUNK:02d}.json.gz"
                if path.exists():
                    continue
                if time.time() > deadline:
                    print("time limit; resume next run"); return False
                q = urllib.parse.urlencode(dict(latitude=",".join(f"{p['lat']:.4f}" for p in part),
                                                longitude=",".join(f"{p['lon']:.4f}" for p in part),
                                                models=model, hourly=hourly, start_date=a, end_date=b,
                                                timezone="GMT"))
                for attempt in range(4):
                    try:
                        raw = json.loads(get("https://previous-runs-api.open-meteo.com/v1/forecast?" + q))
                        break
                    except urllib.error.HTTPError as e:
                        if e.code == 429:
                            print("rate limited; resume next run"); return False
                        if attempt == 3: raise
                    except (OSError, ValueError):
                        if attempt == 3: raise
                    time.sleep(10 * (attempt + 1))
                raw = raw if isinstance(raw, list) else [raw]
                if len(raw) != len(part):
                    raise ValueError("location count mismatch")
                write(path, dict(model=model, start=a, end=b, stations=[p["label"] for p in part],
                                 hourly=[r["hourly"] for r in raw], units=raw[0]["hourly_units"]))
                print("wrote", path.relative_to(DATA), flush=True)
                time.sleep(2)
    return True


def observations(st):
    path = DATA / "observations.json.gz"
    if path.exists():
        return
    rows = []
    for p in st:
        for line in get(GHCN + p["label"] + ".csv").decode().splitlines():
            f = line.split(",")
            if len(f) >= 8 and f[2] in ("PRCP", "SNOW") and "20240101" <= f[1] <= "20261231":
                rows.append(f[:8])
    write(path, dict(source=GHCN, stations=[p["label"] for p in st], columns=
                     ["station", "date", "element", "value", "mflag", "qflag", "sflag", "obs_time"], rows=rows))
    print("observations", len(rows))


def main():
    st = stations()
    deadline = time.time() + float(os.environ.get("Q16_MINUTES", "100")) * 60
    write_meta = DATA / "stations.json"
    if not write_meta.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        write_meta.write_text(json.dumps(dict(radius_km=RADIUS_KM, center=STL, stations=st), indent=1))
    observations(st)
    done = forecasts(st, deadline)
    print("complete" if done else "incomplete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
