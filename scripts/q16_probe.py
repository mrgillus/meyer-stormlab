"""Q16 step 1: Open-Meteo Previous Runs archive availability probe (counts only, no scores).

For each candidate model name, variable and lead (days 1/3/5) at KSTL, count non-null
hourly values per month over the cold seasons. Writes data/q16/availability.json.
"""
import datetime as dt
import json
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "q16" / "availability.json"
LAT, LON = 38.7525, -90.3736
MODELS = ("ncep_gfs_global", "gfs_seamless", "ncep_gfs025", "ecmwf_ifs025", "ecmwf_ifs04",
          "ecmwf_ifs", "ecmwf_aifs025", "cmc_gem_gdps", "gem_seamless", "gem_global",
          "icon_global", "icon_seamless")
VARS = ("snowfall", "precipitation", "temperature_2m")
LEADS = (1, 3, 5)
UA = "StormLabResearch/1.0 noncommercial weather research"


def seasons(today):
    out = []
    for y in range(2021, today.year + 1):
        a, b = dt.date(y, 10, 1), min(dt.date(y + 1, 3, 31), today - dt.timedelta(days=1))
        if a < b:
            out.append((a, b))
    return out


def fetch(model, a, b):
    hourly = [f"{v}_previous_day{d}" for v in VARS for d in LEADS]
    q = urllib.parse.urlencode(dict(latitude=LAT, longitude=LON, models=model,
                                    hourly=",".join(hourly), start_date=a.isoformat(),
                                    end_date=b.isoformat(), timezone="GMT"))
    url = "https://previous-runs-api.open-meteo.com/v1/forecast?" + q
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read()), None
        except urllib.error.HTTPError as e:
            body = e.read()[:300].decode("utf-8", "replace")
            if e.code == 400:
                return None, f"HTTP 400: {body}"
            err = f"HTTP {e.code}: {body}"
        except (OSError, ValueError) as e:
            err = repr(e)
        time.sleep(5 * (attempt + 1))
    return None, err


def main():
    today = dt.datetime.now(dt.timezone.utc).date()
    result = {"probed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "point": [LAT, LON], "note": "non-null hourly counts per month only; nothing scored",
              "models": {}}
    for model in MODELS:
        counts = defaultdict(lambda: defaultdict(int))
        hours = defaultdict(int)
        errors = []
        for a, b in seasons(today):
            raw, err = fetch(model, a, b)
            time.sleep(1)
            if err:
                errors.append(f"{a}..{b}: {err}")
                continue
            h = raw.get("hourly", {})
            for i, t in enumerate(h.get("time", [])):
                m = t[:7]
                hours[m] += 1
                for k, vals in h.items():
                    if k != "time" and vals[i] is not None:
                        counts[m][k] += 1
        result["models"][model] = {
            "errors": errors,
            "months": {m: {"hours": hours[m], **{k: counts[m].get(k, 0)
                       for k in (f"{v}_previous_day{d}" for v in VARS for d in LEADS)}}
                       for m in sorted(hours)}}
        print(model, "errors:", len(errors), "months:", len(hours), flush=True)
        OUT.parent.mkdir(parents=True, exist_ok=True)  # saved after every model, so a timeout keeps what was probed
        OUT.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    # Compact log summary: first month with >=90% coverage of snowfall/precip day5 per model.
    for model, r in result["models"].items():
        for k in ("snowfall_previous_day5", "precipitation_previous_day5"):
            full = [m for m, c in r["months"].items() if c["hours"] and c[k] >= 0.9 * c["hours"]]
            print(f"{model:18s} {k:28s} months>=90%: {len(full):3d} first: {full[0] if full else '-'}")


if __name__ == "__main__":
    main()
