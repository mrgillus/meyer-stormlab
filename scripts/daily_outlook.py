"""Build data/events/daily.json: the homepage's day-by-day forecast (owner request 2026-12-25).

Rules (owner, 2026-12-25):
- The homepage is a vertical day-by-day forecast. Light "signal" weather (drizzle, light snow, fog and so on)
  shows only as that day's conditions and never creates an event.
- A day is an event day only when at least 2 of the 4 global models cross one of the event lines (the bold
  lines on the dials: 2 in snow, 3 h ice, 1.25 in rain, 1 h thunder, 45 mph gusts, low <= 10 F, high >= 100 F),
  judged on the worst of the page towns. Consecutive event days are one event.
- An event gets a name only once it has met that bar in forecasts on 2 or more consecutive days (Central time,
  by forecast capture date). A name, once given, is kept for that event and is never reused.

Everything is raw deterministic model output from data/history.json (Open-Meteo captures), the same source as
the dials. Model counts are model support, not probabilities. Missing model days are never read as "nothing".
"""
import datetime as dt
import json
import os
import statistics
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import event_dials as ed  # noqa: E402
from event_watch import EVENT_NAMES  # noqa: E402

ROOT = os.path.dirname(HERE)
HISTORY = os.path.join(ROOT, "data", "history.json")
INDEX = os.path.join(ROOT, "data", "events", "index.json")
NAMES = os.path.join(ROOT, "data", "events", "daily_names.json")
OUT = os.path.join(ROOT, "data", "events", "daily.json")
CT = ZoneInfo("America/Chicago")

MODELS = ed.MODELS
DAY_TOWN = "St. Louis"
DAYS_AHEAD = 10
MIN_MODELS = 2          # models that must cross a line for an event day
NAME_STREAK_DAYS = 2    # consecutive forecast days an event must hold before it is named
NAME_MIN_HOURS = 24     # ...and for at least this long (holding across midnight alone is not 2 days)
MAX_RUNS = ed.MAX_RUNS

# (key, dials field, label, test)
HAZARDS = [
    ("snow", "snow_in", "Heavy snow", lambda v: v >= ed.LINES["snow_in"]),
    ("ice", "ice_hours", "Ice", lambda v: v >= ed.LINES["ice_hours"]),
    ("rain", "precip_in", "Heavy rain", lambda v: v >= ed.LINES["precip_in"]),
    ("thunder", "thunder_hours", "Thunderstorms", lambda v: v >= ed.LINES["thunder_hours"]),
    ("wind", "gust_mph", "Strong wind", lambda v: v >= ed.LINES["gust_mph"]),
    ("cold", "low_f", "Severe cold", lambda v: v <= ed.LINES["low_f"]),
    ("heat", "high_f", "Extreme heat", lambda v: v >= ed.LINES["high_f"]),
]
HAZARD_LABEL = {k: label for k, _, label, _ in HAZARDS}
# Dial kinds (event-dials.js KIND_HZ) for each hazard, so the dial highlights the right slices.
HAZARD_KIND = {"snow": "snow", "ice": "ice", "rain": "precipitation", "thunder": "thunderstorm",
               "wind": "wind", "cold": "cold", "heat": "heat"}

# Day conditions from St. Louis hourly weather codes (WMO). Signals only; never an event.
CONDITIONS = [
    ("thunder", "Thunder", {95, 96, 99}),
    ("freezing", "Freezing drizzle or rain", {56, 57, 66, 67}),
    ("snow", "Snow", {71, 73, 75, 77, 85, 86}),
    ("rain", "Rain", {61, 63, 65, 80, 81, 82}),
    ("drizzle", "Drizzle", {51, 53, 55}),
    ("fog", "Fog", {45, 48}),
]


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x


def ct_date(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(CT).date().isoformat()


def day_list(today, n=DAYS_AHEAD):
    t = dt.date.fromisoformat(today)
    return [(t + dt.timedelta(days=i)).isoformat() for i in range(n)]


def hazard_day(capture, day):
    """{hazard: [models crossing]} and the models that reach the day, worst of the page towns."""
    values = {m: ed.model_window(capture, m, [day]) for m in MODELS}
    have = [m for m in MODELS if values[m] is not None]
    hits = {}
    for key, field, _, test in HAZARDS:
        ms = [m for m in have if _num(values[m].get(field)) and test(values[m][field])]
        if ms:
            hits[key] = ms
    return hits, have


def event_days(capture, days):
    """{day: [hazards with >= MIN_MODELS models]} for the days this capture covers."""
    out = {}
    for d in days:
        hits, _ = hazard_day(capture, d)
        met = sorted(k for k, ms in hits.items() if len(ms) >= MIN_MODELS)
        if met:
            out[d] = met
    return out


def town_day(capture, day):
    """St. Louis line for the day: median high/low, model ranges, condition counts."""
    town = (capture.get("locations") or {}).get(DAY_TOWN) or {}
    highs, lows, precip, snow, have = [], [], [], [], []
    cond = {k: [] for k, _, _ in CONDITIONS}
    for m in MODELS:
        daily = (town.get(m) or {}).get("daily") or {}
        times = daily.get("time") or []
        if day not in times:
            continue
        i = times.index(day)

        def g(key):
            col = daily.get(key) or []
            return col[i] if i < len(col) and _num(col[i]) else None
        hi, lo, p, s = g("temperature_2m_max"), g("temperature_2m_min"), g("precipitation_sum"), g("snowfall_sum")
        if hi is None and lo is None and p is None:
            continue
        have.append(m)
        if hi is not None:
            highs.append(hi)
        if lo is not None:
            lows.append(lo)
        if p is not None:
            precip.append(p)
        if s is not None:
            snow.append(s)
        hourly = (town.get(m) or {}).get("hourly") or {}
        codes = {int(c) for t, c in zip(hourly.get("time") or [], hourly.get("weather_code") or [])
                 if t[:10] == day and _num(c)}
        for key, _, set_ in CONDITIONS:
            if codes & set_:
                cond[key].append(m)

    def rng(xs):
        return [round(min(xs), 2), round(max(xs), 2)] if xs else None
    conditions = [{"key": k, "label": label, "models": cond[k]} for k, label, _ in CONDITIONS if cond[k]]
    return {
        "models_available": have,
        "high_f": round(statistics.median(highs)) if highs else None,
        "low_f": round(statistics.median(lows)) if lows else None,
        "high_range": rng(highs), "low_range": rng(lows),
        "precip_in": rng(precip), "snow_in": rng(snow),
        "conditions": conditions,
    }


def spans(met_days):
    """Group consecutive event days into spans: [(start, end, hazards)]."""
    out = []
    for d in sorted(met_days):
        if out and (dt.date.fromisoformat(out[-1][1]) + dt.timedelta(days=1)).isoformat() == d:
            s, _, hz = out[-1]
            out[-1] = (s, d, sorted(set(hz) | set(met_days[d])))
        else:
            out.append((d, d, list(met_days[d])))
    return out


def _near(a0, a1, b0, b1, slack=1):
    lo = (dt.date.fromisoformat(a0) - dt.timedelta(days=slack)).isoformat()
    hi = (dt.date.fromisoformat(a1) + dt.timedelta(days=slack)).isoformat()
    return b0 <= hi and b1 >= lo


def present_in(capture, start, end, hazards):
    """Whether this capture already showed the event: an event day within a day of the span, sharing a hazard."""
    lo = (dt.date.fromisoformat(start) - dt.timedelta(days=1))
    days = [(lo + dt.timedelta(days=i)).isoformat()
            for i in range((dt.date.fromisoformat(end) - lo).days + 2)]
    met = event_days(capture, days)
    return any(set(hz) & set(hazards) for hz in met.values())


def streak(captures, start, end, hazards):
    """(days, hours): consecutive Central-time capture dates, ending at the latest capture's date, that showed
    the event; and hours from the earliest capture in that run that showed it to the latest capture."""
    if not captures:
        return 0, 0.0
    by_date = {}
    for c in captures:
        by_date.setdefault(ct_date(c["retrieved_at"]), []).append(c)
    d = dt.date.fromisoformat(ct_date(captures[-1]["retrieved_at"]))
    n, first = 0, None
    while d.isoformat() in by_date:
        showing = [c for c in by_date[d.isoformat()] if present_in(c, start, end, hazards)]
        if not showing:
            break
        n += 1
        first = showing[0]["retrieved_at"]
        d -= dt.timedelta(days=1)
    hours = (_ts(captures[-1]["retrieved_at"]) - _ts(first)).total_seconds() / 3600 if first else 0.0
    return n, hours


def _ts(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def taken_names(index, registry):
    taken = {e["name"] for e in registry.get("events", [])}
    for g in (index or {}).get("event_groups") or []:
        if g.get("name"):
            taken.add(g["name"])
        taken.update(g.get("former_names") or [])
    return taken


def next_name(taken):
    for name in EVENT_NAMES:
        if name not in taken:
            return name
    for a in EVENT_NAMES:
        for b in EVENT_NAMES:
            if a != b and f"{a} {b}" not in taken:
                return f"{a} {b}"
    raise RuntimeError("event names exhausted")


def dial_runs(captures, days):
    runs = []
    for c in captures:
        models = {m: ed.model_window(c, m, days) for m in MODELS}
        if any(v is not None for v in models.values()):
            runs.append({"captured_at": c["retrieved_at"], "models": models})
    return runs[-MAX_RUNS:]


def build(history, index, registry, today, now=None):
    now = now or dt.datetime.now(dt.timezone.utc).isoformat()
    captures = sorted((c for c in history if isinstance(c, dict) and c.get("retrieved_at") and c.get("locations")),
                      key=lambda c: c["retrieved_at"])
    registry = {"schema": 1, "events": list((registry or {}).get("events") or [])}
    if not captures:
        return {"schema": 1, "generated_at": now, "source_latest_capture": None, "days": [], "events": []}, registry
    latest = captures[-1]
    days = day_list(today)
    met = event_days(latest, days)
    taken = taken_names(index, registry)
    events = []
    for n, (start, end, hazards) in enumerate(spans(met)):
        span = ed.window_days(start, end)
        run_streak, run_hours = streak(captures, start, end, hazards)
        match = next((r for r in registry["events"] if not r.get("withdrawn")
                      if _near(r["start_date"], r["end_date"], start, end) and set(r["hazards"]) & set(hazards)), None)
        name = match["name"] if match else None
        if not name and run_streak >= NAME_STREAK_DAYS and run_hours >= NAME_MIN_HOURS:
            name = next_name(taken)
            taken.add(name)
            match = {"name": name, "first_named_at": now, "first_named_capture": latest["retrieved_at"]}
            registry["events"].append(match)
        if match:
            match.update({"start_date": start, "end_date": end,
                          "hazards": sorted(set(match.get("hazards") or []) | set(hazards)),
                          "last_seen_capture": latest["retrieved_at"]})
        eid = f"day-{start}-{'-'.join(hazards)}"
        label = " and ".join(HAZARD_LABEL[h] for h in hazards)
        dial = {"group_id": eid, "name": name or label, "start_date": start, "end_date": end,
                "kinds": sorted({HAZARD_KIND[h] for h in hazards}), "runs": dial_runs(captures, span), "clock": None}
        current = start <= today <= end
        if current and name:
            town = (latest.get("locations") or {}).get(ed.CLOCK_TOWN) or {}
            sr = (latest.get("short_range") or {}).get(ed.CLOCK_TOWN) or {}
            models = {m: ed.clock_hours(town.get(m), span) for m in MODELS}
            models.update({m: ed.clock_hours(sr.get(m), span) for m in ed.SHORT_RANGE})
            if any(v is not None for v in models.values()):
                dial["clock"] = {"location": ed.CLOCK_TOWN, "captured_at": latest["retrieved_at"],
                                 "days": span, "models": models}
        support = {}
        for d in span:
            hits, have = hazard_day(latest, d)
            support[d] = {h: {"models": hits.get(h, []), "of": len(have)} for h in hazards}
        events.append({"id": eid, "name": name, "label": label, "start_date": start, "end_date": end,
                       "hazards": hazards, "current": current, "streak_days": run_streak, "streak_hours": round(run_hours, 1),
                       "support": support, "dial": dial})
    by_day = {d: e["id"] for e in events for d in ed.window_days(e["start_date"], e["end_date"])}
    rows = []
    for d in days:
        line = town_day(latest, d)
        if not line["models_available"]:
            continue
        line.update({"date": d, "event_id": by_day.get(d)})
        rows.append(line)
    out = {"schema": 1, "generated_at": now, "source_latest_capture": latest["retrieved_at"],
           "location": DAY_TOWN, "models": MODELS, "lines": ed.LINES, "min_models": MIN_MODELS,
           "name_streak_days": NAME_STREAK_DAYS, "days": rows, "events": events,
           "note": "Raw deterministic model output. Day lines are St. Louis (median of the models that reach "
                   "the day); events use the worst of the page towns. Model counts are model support, "
                   "not probabilities."}
    return out, registry


def main():
    with open(HISTORY) as f:
        history = json.load(f)
    index = ed_read(INDEX, {})
    registry = ed_read(NAMES, {"schema": 1, "events": []})
    today = dt.datetime.now(CT).date().isoformat()
    out, registry = build(history, index, registry, today)
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    with open(NAMES, "w") as f:
        json.dump(registry, f, indent=1)
        f.write("\n")
    named = [e["name"] for e in out["events"] if e["name"]]
    print(f"daily: {len(out['days'])} day(s), {len(out['events'])} event(s), named: {named or 'none'}")
    return 0


def ed_read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


if __name__ == "__main__":
    sys.exit(main())
