"""Owner request 2026-12-09: per-cycle GEFS member count for the Dec 13-16 snow window.

Raw model support only (member counts), not a probability; not shown on the page. Snow is estimated
as 6 h APCP where GEFS calls it snow (CSNOW), 10:1, at the 0.5 deg grid point nearest each place.
Window: 6 h buckets ending 2026-12-13 18Z .. 2026-12-16 12Z (Sun noon - Wed 6 AM Central).
Each completed cycle is written once to data/gefs_snow_count/<YYYYMMDDHH>.json (add-only); a cycle
with any member or field missing is not written. Usage: python scripts/gefs_snow_count.py [YYYYMMDDHH]
"""
import datetime as dt
import json
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import regional_archive as src
import gefs_stations as S

OUT = Path(__file__).resolve().parents[1] / "data/gefs_snow_count"
FIRST_END, LAST_END = dt.datetime(2026, 12, 13, 18), dt.datetime(2026, 12, 16, 12)
PTS = {"Wentzville": (38.8114, -90.8529), "St. Louis": (38.6270, -90.1994), "St. Charles": (38.7881, -90.4974),
       "Affton": (38.5581, -90.3366), "Wildwood": (38.5920, -90.5587), "Washington": (38.5584, -91.0121),
       "Belleville": (38.5201, -89.9839), "Alton": (38.8906, -90.1843), "Peoria": (40.6936, -89.5890),
       "Springfield IL": (39.7817, -89.6501)}
MEMBERS = ["gec00"] + [f"gep{i:02d}" for i in range(1, 31)]
BASE = "https://noaa-gefs-pds.s3.amazonaws.com/"


def url(init, m, h):
    return f"{BASE}gefs.{init:%Y%m%d}/{init:%H}/atmos/pgrb2ap5/{m}.t{init:%H}z.pgrb2a.0p50.f{h:03d}"


def hours(init):
    first = max(6, int((FIRST_END - init).total_seconds() // 3600))
    return list(range(first, int((LAST_END - init).total_seconds() // 3600) + 1, 6))


def available(init):
    h = hours(init)[-1]
    try:
        return all(src.fetch(url(init, m, h) + ".idx").status_code == 200 for m in (MEMBERS[0], MEMBERS[-1]))
    except Exception:
        return False


def one(init, m, h, points):
    err = None
    for _ in range(3):
        try:
            u, out = url(init, m, h), {}
            for r in src.index(u):
                p = r[2]
                if p[4] == "surface" and p[3] in ("APCP", "CSNOW") and p[5].startswith(f"{h - 6}-{h} hour"):
                    out[p[3]] = S.decode(u, r, points)["values"]
            if set(out) == {"APCP", "CSNOW"}:
                return m, out
            err = ValueError(f"missing APCP/CSNOW {m} f{h:03d}")
        except Exception as e:
            err = e
    raise err


def run(init):
    names, points = list(PTS), list(PTS.values())
    jobs = [(m, h) for m in MEMBERS for h in hours(init)]
    with ThreadPoolExecutor(16) as ex:
        res = list(ex.map(lambda a: one(init, a[0], a[1], points), jobs))
    snow = {m: [0.0] * len(names) for m in MEMBERS}
    liq = {m: [0.0] * len(names) for m in MEMBERS}
    for m, o in res:
        for i in range(len(names)):
            liq[m][i] += o["APCP"][i]
            snow[m][i] += o["APCP"][i] * o["CSNOW"][i] / 25.4 * 10
    summary = {}
    for i, n in enumerate(names):
        s = [snow[m][i] for m in MEMBERS]
        summary[n] = {f"ge{t}in": sum(x >= t for x in s) for t in (1, 3, 6, 10)}
        summary[n].update(median_in=round(st.median(s), 1), max_in=round(max(s), 1))
    return {"init": f"{init:%Y%m%d%H}", "members": len(MEMBERS), "window_utc": [str(FIRST_END), str(LAST_END)],
            "note": "member counts are raw model support, not probabilities; 10:1 where GEFS types precip as snow",
            "summary": summary,
            "snow_in": {m: [round(v, 2) for v in snow[m]] for m in MEMBERS},
            "liq_mm": {m: [round(v, 2) for v in liq[m]] for m in MEMBERS}, "names": names}


def latest():
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    init = now.replace(hour=now.hour // 6 * 6)
    for _ in range(8):
        if available(init):
            return init
        init -= dt.timedelta(hours=6)
    raise SystemExit("no complete GEFS cycle found")


def main():
    init = dt.datetime.strptime(sys.argv[1], "%Y%m%d%H") if len(sys.argv) > 1 else latest()
    path = OUT / f"{init:%Y%m%d%H}.json"
    if path.exists():
        print(f"{init:%Y%m%d%H} already counted:", path)
    else:
        if init >= FIRST_END - dt.timedelta(hours=6):
            raise SystemExit("window has started; counting stopped")
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(run(init), indent=1) + "\n")
    rows = [json.loads(p.read_text()) for p in sorted(OUT.glob("*.json"))]
    for n in ("St. Louis", "Wentzville", "Peoria"):
        print(n + ": " + "  ".join(f"{r['init']} >=6\":{r['summary'][n]['ge6in']} >=3\":{r['summary'][n]['ge3in']} "
                                    f"med {r['summary'][n]['median_in']}" for r in rows[-4:]))


if __name__ == "__main__":
    main()
