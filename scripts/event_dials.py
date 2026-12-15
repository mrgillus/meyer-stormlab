"""Build data/events/dials.json: per-model numbers behind the event dials on the page.

Owner request 2026-12-15: an event in progress gets a storm clock (St. Louis hour by hour, one ring per
model); an event still ahead gets a model target with a slider through every forecast capture.

Everything here is raw deterministic model output from data/history.json (Open-Meteo captures), the same
source the event catalog uses. Values are model forecasts, never observations or probabilities.
"""
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HISTORY = os.path.join(ROOT, "data", "history.json")
INDEX = os.path.join(ROOT, "data", "events", "index.json")
OUT = os.path.join(ROOT, "data", "events", "dials.json")
CT = ZoneInfo("America/Chicago")

MODELS = ["GFS", "ECMWF", "GEM", "ICON"]
SHORT_RANGE = ["HRRR", "RRFS"]
CLOCK_TOWN = "St. Louis"
MAX_RUNS = 12          # captures shown on the slider (about three days at four a day)
LOOKAHEAD_DAYS = 10    # events starting further out than this get no dial
ICE_CODES = {56, 57, 66, 67}
THUNDER_CODES = {95, 96, 99}
# Event lines, the same thresholds the event catalog uses (scripts/event_watch.py THRESHOLDS).
LINES = {"snow_in": 2.0, "ice_hours": 3, "precip_in": 1.25, "thunder_hours": 1,
         "gust_mph": 45, "low_f": 10, "high_f": 100}
FIELDS = ["snow_in", "precip_in", "gust_mph", "low_f", "high_f", "ice_hours", "thunder_hours"]


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x


def window_days(start, end):
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    return [(a + dt.timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def model_window(capture, model, days):
    """Worst value across the page towns for one model over the event days, or None when any town
    lacks any of the days (a model that does not reach the window must not read as 'nothing')."""
    out = {"snow_in": 0.0, "precip_in": 0.0, "gust_mph": 0.0, "low_f": None, "high_f": None,
           "ice_hours": 0, "thunder_hours": 0}
    towns = 0
    for town, models in (capture.get("locations") or {}).items():
        block = (models or {}).get(model)
        daily = (block or {}).get("daily") or {}
        times = daily.get("time") or []
        if not all(d in times for d in days):
            return None
        idx = [times.index(d) for d in days]

        def vals(key):
            col = daily.get(key) or []
            return [col[i] for i in idx if i < len(col) and _num(col[i])]
        snow, precip = vals("snowfall_sum"), vals("precipitation_sum")
        if len(snow) != len(days) or len(precip) != len(days):
            return None
        towns += 1
        out["snow_in"] = max(out["snow_in"], sum(snow))
        out["precip_in"] = max(out["precip_in"], sum(precip))
        gusts, lows, highs = vals("wind_gusts_10m_max"), vals("temperature_2m_min"), vals("temperature_2m_max")
        if gusts:
            out["gust_mph"] = max(out["gust_mph"], max(gusts))
        if lows:
            out["low_f"] = min(lows) if out["low_f"] is None else min(out["low_f"], min(lows))
        if highs:
            out["high_f"] = max(highs) if out["high_f"] is None else max(out["high_f"], max(highs))
        hourly = block.get("hourly") or {}
        codes = [c for t, c in zip(hourly.get("time") or [], hourly.get("weather_code") or [])
                 if t[:10] in days and _num(c)]
        out["ice_hours"] = max(out["ice_hours"], sum(1 for c in codes if c in ICE_CODES))
        out["thunder_hours"] = max(out["thunder_hours"], sum(1 for c in codes if c in THUNDER_CODES))
    if not towns:
        return None
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


def clock_hours(block, days):
    """[snow_in, rain_in, weather_code] for every hour of the event days at the clock town (None if missing)."""
    hourly = (block or {}).get("hourly") or {}
    rows = {}
    for i, t in enumerate(hourly.get("time") or []):
        if t[:10] not in days:
            continue
        def g(key):
            col = hourly.get(key) or []
            return col[i] if i < len(col) and _num(col[i]) else None
        snow, rain, showers, code = g("snowfall"), g("rain"), g("showers"), g("weather_code")
        if code is None and snow is None and rain is None:
            continue
        rows[t] = [round(snow or 0.0, 3), round((rain or 0.0) + (showers or 0.0), 3),
                   int(code) if code is not None else None]
    want = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    if not any(k in rows for k in want):
        return None
    return [rows.get(k) for k in want]


def build(history, index, today):
    captures = [c for c in history if isinstance(c, dict) and c.get("retrieved_at") and c.get("locations")]
    captures.sort(key=lambda c: c["retrieved_at"])
    horizon = (dt.date.fromisoformat(today) + dt.timedelta(days=LOOKAHEAD_DAYS)).isoformat()
    events = []
    for g in index.get("event_groups") or []:
        if g.get("status") == "forecast_window_passed" or g.get("end_date", "") < today or g.get("start_date", "") > horizon:
            continue
        days = window_days(g["start_date"], g["end_date"])
        runs = []
        for c in captures:
            models = {m: model_window(c, m, days) for m in MODELS}
            if any(v is not None for v in models.values()):
                runs.append({"captured_at": c["retrieved_at"], "models": models})
        runs = runs[-MAX_RUNS:]
        ev = {"group_id": g["id"], "name": g.get("name"), "start_date": g["start_date"],
              "end_date": g["end_date"], "kinds": sorted({m.split("-")[0] for m in g.get("mode_ids") or []}),
              "runs": runs, "clock": None}
        if g["start_date"] <= (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat() and captures:
            last = captures[-1]
            town = (last.get("locations") or {}).get(CLOCK_TOWN) or {}
            sr = (last.get("short_range") or {}).get(CLOCK_TOWN) or {}
            models = {m: clock_hours(town.get(m), days) for m in MODELS}
            models.update({m: clock_hours(sr.get(m), days) for m in SHORT_RANGE})
            if any(v is not None for v in models.values()):
                ev["clock"] = {"location": CLOCK_TOWN, "captured_at": last["retrieved_at"], "days": days,
                               "models": models}
        if ev["runs"] or ev["clock"]:
            events.append(ev)
    return {"schema": 1, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source_latest_capture": captures[-1]["retrieved_at"] if captures else None,
            "towns": sorted({t for c in captures[-1:] for t in (c.get("locations") or {})}),
            "lines": LINES, "fields": FIELDS, "events": events,
            "note": "Raw deterministic model output (worst of the page towns; clock at St. Louis). "
                    "Model forecasts, not observations or probabilities."}


def main():
    with open(HISTORY) as f:
        history = json.load(f)
    with open(INDEX) as f:
        index = json.load(f)
    today = dt.datetime.now(CT).date().isoformat()
    out = build(history, index, today)
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"dials: {len(out['events'])} event(s), {sum(len(e['runs']) for e in out['events'])} run rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
