"""Build a persistent, source-traceable regional pattern-watch catalog.

Uses existing, stitched Open-Meteo forecast captures. Never claims a model
initialization time, a calibrated probability, or a ground observation.
No network calls and no third-party dependencies.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import pathlib
import re
import statistics
from collections import defaultdict
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEST = DATA / "events"
UTC = dt.timezone.utc
CT = ZoneInfo("America/Chicago")
SCHEMA = 1
MODELS = ("GFS", "ECMWF", "GEM", "ICON")
# Short-range models (snapshot["short_range"]); shown separately and never counted with MODELS.
SHORT_MODELS = ("HRRR", "RRFS")
PLACES = ("Wentzville", "St. Louis", "St. Charles", "Affton", "Wildwood",
          "Washington", "Belleville", "Alton")
# Event names: Missouri birds, trees, wildflowers and stones. No weather words
# (an event called "Gale" that is only drizzle misleads) and no place names
# (they read as locations). Handed out A-Z in rounds; a name is used once, ever.
_NAMES_BY_LETTER = {
    "A": ("Aster", "Avocet", "Agate", "Aspen", "Azalea", "Anise"),
    "B": ("Bluebell", "Bobwhite", "Basswood", "Bergamot", "Bittern", "Buckeye", "Bunting"),
    "C": ("Cardinal", "Clover", "Coneflower", "Chickadee", "Cypress", "Catalpa", "Crane"),
    "D": ("Dahlia", "Dove", "Daisy", "Dunlin", "Damson", "Dewberry", "Dipper"),
    "E": ("Egret", "Elm", "Elderberry", "Emerald", "Eider"),
    "F": ("Finch", "Fern", "Foxglove", "Flicker", "Fennel", "Feldspar", "Falcon"),
    "G": ("Goldenrod", "Grosbeak", "Garnet", "Ginkgo", "Grebe", "Gentian", "Granite"),
    "H": ("Heron", "Hickory", "Hazel", "Harrier", "Heather", "Hemlock"),
    "I": ("Iris", "Ibis", "Ivy", "Ironwood", "Iolite"),
    "J": ("Jasper", "Jay", "Jasmine", "Jonquil", "Jade"),
    "K": ("Killdeer", "Kingfisher", "Kinglet", "Kyanite"),
    "L": ("Larkspur", "Lark", "Laurel", "Lupine", "Loon", "Lilac", "Lichen"),
    "M": ("Magnolia", "Mallard", "Marigold", "Merlin", "Mica", "Mulberry", "Myrtle"),
    "N": ("Nuthatch", "Nettle", "Nighthawk", "Nutmeg"),
    "O": ("Oriole", "Osprey", "Oak", "Opal", "Orchid"),
    "P": ("Pawpaw", "Plover", "Persimmon", "Primrose", "Phoebe", "Pecan", "Pyrite"),
    "Q": ("Quail", "Quince"),
    "R": ("Redbud", "Robin", "Ruby", "Redstart", "Rosemary"),
    "S": ("Sassafras", "Sparrow", "Sycamore", "Sumac", "Swallow", "Sorrel", "Slate"),
    "T": ("Tanager", "Thistle", "Trillium", "Tern", "Topaz", "Tamarack", "Teal"),
    "V": ("Violet", "Vireo", "Verbena", "Veery"),
    "W": ("Wren", "Walnut", "Warbler", "Waxwing", "Wisteria", "Wintergreen"),
    "Y": ("Yucca", "Yellowthroat", "Yew"),
    "Z": ("Zinnia", "Zircon"),
}
EVENT_NAMES = tuple(names[k] for k in range(max(map(len, _NAMES_BY_LETTER.values())))
                    for _, names in sorted(_NAMES_BY_LETTER.items()) if k < len(names))
assert len(set(EVENT_NAMES)) == len(EVENT_NAMES), "duplicate event name"
REPEAT_NAME = re.compile(r"( \d+| \(split( \d+)?\))$")   # legacy "Birch 2" / "X (split)"
# Screening criteria, not official warning thresholds or event probabilities.
THRESHOLDS = {
    "snow": ("snowfall_sum", 2.0, "gte", "in"),
    "light_snow": ("weather_code", 1, "gte", "signal"),
    "rain": ("rain_sum", 0.25, "gte", "in"),
    "showers": ("showers_sum", 0.25, "gte", "in"),
    "drizzle": ("weather_code", 1, "gte", "signal"),
    "ice": ("weather_code", 1, "gte", "signal"),
    "thunderstorm": ("weather_code", 1, "gte", "signal"),
    "fog": ("weather_code", 1, "gte", "signal"),
    "freeze": ("temperature_2m_min", 32, "lte", "F"),
    "warm_day": ("temperature_2m_max", 2.0, "gte", "sigma"),
    "cold_day": ("temperature_2m_max", -2.0, "lte", "sigma"),
    "warm_night": ("temperature_2m_min", 2.0, "gte", "sigma"),
    "cold_night": ("temperature_2m_min", -2.0, "lte", "sigma"),
    "heat_stress": ("apparent_temperature_max", 105, "gte", "F"),
    "cold_stress": ("apparent_temperature_min", 0, "lte", "F"),
    "precipitation": ("precipitation_sum", 1.25, "gte", "in"),
    "wind": ("wind_gusts_10m_max", 45.0, "gte", "mph"),
    "cold": ("temperature_2m_min", 10.0, "lte", "F"),
    "heat": ("temperature_2m_max", 100.0, "gte", "F"),
}
LABELS = {
    "snow": "Accumulating snowfall",
    "light_snow": "Light snow / flurries",
    "rain": "Rainfall",
    "showers": "Convective showers",
    "drizzle": "Drizzle",
    "ice": "Freezing rain / drizzle signal",
    "thunderstorm": "Thunderstorm signal",
    "fog": "Fog signal",
    "freeze": "Freezing temperature",
    "warm_day": "Unusually warm daytime highs",
    "cold_day": "Unusually cold daytime highs",
    "warm_night": "Unusually warm overnight lows",
    "cold_night": "Unusually cold overnight lows",
    "heat_stress": "Dangerous apparent heat signal",
    "cold_stress": "Dangerous apparent cold signal",
    "precipitation": "Heavy precipitation signal",
    "wind": "Strong wind signal",
    "cold": "Unusual cold signal",
    "heat": "Extreme heat signal",
}
# Daily weather code represents the day's most severe coded condition, not
# every phenomenon. A negative below means no matching code, not no hazard.
CODE_HITS = {
    "light_snow": {71, 77, 85},
    "drizzle": {51, 53, 55},
    "ice": {56, 57, 66, 67},
    "thunderstorm": {95, 96, 97, 99},
    "fog": {45, 48},
}
VALID_CODES = {0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66,
               67, 71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 97, 99}
ROUTINE_KINDS = {"rain", "showers", "drizzle", "light_snow", "fog"}
# Keep the legacy freeze rule for archival compatibility, but do not flag
# routine freezing temperatures or let them join/extend named events.
CONTEXT_ONLY_KINDS = {"freeze"}
# Owner 2026-12-04: drizzle alone is not an event. Drizzle is still detected and archived, and still shows as
# the drizzle level of the wet ladder inside an event, but it does not start an event group or stretch its dates.
# Owner 2026-12-05: drizzle may still link two neighbouring groups when it fills the days between them (a drizzly
# Saturday between Friday's rain and Sunday's heavy rain is one event), within MAX_GROUP_DAYS.
# Owner 2026-12-13: only hazards start or extend an event. Rain, showers, drizzle, fog, light snow/flurries and
# warm/cold-for-the-season temperatures are still detected, archived and shown inside an event, but they never
# create one, stretch its dates, or link two events together. (This replaces the 2026-12-05 drizzle-link rule.)
EVENT_KINDS = {"snow", "ice", "thunderstorm", "precipitation", "wind", "cold", "heat", "heat_stress", "cold_stress"}
NO_GROUP_KINDS = set(THRESHOLDS) - EVENT_KINDS - CONTEXT_ONLY_KINDS
ANOMALY_KINDS = {"warm_day", "cold_day", "warm_night", "cold_night"}
UNIT_ALIASES = {
    "in": {"inch": 1., "in": 1., "cm": 1/2.54, "mm": 1/25.4},
    "mph": {"mp/h": 1., "mph": 1., "km/h": 1/1.609344, "m/s": 2.2369362921},
    "F": {"°F": 1., "°C": None},
}


def read_json(path, default):
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return default


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def parse_time(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def normalized(value, unit, target):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if target == "F" and unit == "°C":
        return value * 9/5 + 32
    multiplier = UNIT_ALIASES[target].get(unit)
    if multiplier is None:
        return None
    return value * multiplier


def anomaly_baseline(snapshot, place, date, kind):
    c = snapshot.get("climatology") or {}
    if c.get("period") != "1991-2020" or c.get("unit") != "F":
        return None
    match = c.get("places", {}).get(place) or {}
    station = c.get("stations", {}).get(match.get("station")) or {}
    values = station.get("days", {}).get(date[5:10]) or {}
    key = "high" if kind.endswith("_day") else "low"
    normal, sd = values.get(key), values.get(key+"_sd")
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (normal,sd)) or sd <= 0:
        return None
    return normal, sd


def screen_value(kind, raw, unit, snapshot=None, place=None, date=None):
    if kind in ANOMALY_KINDS:
        value = normalized(raw, unit, "F")
        baseline = anomaly_baseline(snapshot or {}, place, date or "", kind)
        return (value-baseline[0])/baseline[1] if value is not None and baseline else None
    if kind in CODE_HITS:
        if (str(unit).lower() != "wmo code" or isinstance(raw, bool)
                or not isinstance(raw, (int, float)) or raw not in VALID_CODES):
            return None
        return float(raw in CODE_HITS[kind])
    return normalized(raw, unit, THRESHOLDS[kind][3])


def screened_daily_value(kind, sample, raw, unit, snapshot, place, date):
    value = screen_value(kind, raw, unit, snapshot, place, date)
    if kind != "snow" or value is None or value < THRESHOLDS["snow"][1]:
        return value
    # Conservative accumulation screen, not a snow-depth prediction.
    # Require coincident hourly snowfall and temperature; missing evidence is unknown.
    hourly = sample.get("hourly") or {}
    units = sample.get("hourly_units") or {}
    rows = [(t, snow, temp) for t, snow, temp in zip(
        hourly.get("time") or [], hourly.get("snowfall") or [],
        hourly.get("temperature_2m") or []) if t[:10] == date]
    if len(rows) != 24 or len({t for t, _, _ in rows}) != 24:
        return None
    supported = 0.0
    for _, snow, temp in rows:
        amount = normalized(snow, units.get("snowfall"), "in")
        temperature = normalized(temp, units.get("temperature_2m"), "F")
        if amount is None or temperature is None:
            return None
        if temperature <= 36:
            supported += max(0, amount)
    return min(value, supported)


def captured_signals(snapshot):
    """For each kind, cluster consecutive calendar days across the metro."""
    recorded = parse_time(snapshot["retrieved_at"])
    today = recorded.astimezone(CT).date()
    detected = defaultdict(list)
    for place, by_model in (snapshot.get("locations") or {}).items():
        if not isinstance(by_model, dict):
            continue
        for model, sample in by_model.items():
            if model not in MODELS or not isinstance(sample, dict):
                continue
            daily, units = sample.get("daily") or {}, sample.get("units") or {}
            for idx, date in enumerate(daily.get("time") or []):
                try:
                    day = dt.date.fromisoformat(date)
                except (TypeError, ValueError):
                    continue
                # Daily forecasts may contain partially elapsed hours on day 0.
                if (day - today).days < 0 or (day - today).days > 16:
                    continue
                for kind, (field, threshold, operation, target) in THRESHOLDS.items():
                    if kind in CONTEXT_ONLY_KINDS:
                        continue
                    series = daily.get(field) or []
                    raw = series[idx] if idx < len(series) else None
                    value = screened_daily_value(kind, sample, raw, units.get(field), snapshot, place, date)
                    if value is None:
                        continue
                    hit = value >= threshold if operation == "gte" else value <= threshold
                    if hit:
                        detected[kind].append({
                            "date": day.isoformat(), "place": place,
                            "model": model, "value": round(value, 4),
                        })
    grouped = []
    for kind, hits in detected.items():
        hits.sort(key=lambda x: (x["date"], x["place"], x["model"]))
        segments = []
        for h in hits:
            day = dt.date.fromisoformat(h["date"])
            if not segments or (day - dt.date.fromisoformat(segments[-1][-1]["date"])).days > 1:
                segments.append([])
            segments[-1].append(h)
        for segment in segments:
            dates = sorted({x["date"] for x in segment})
            support = sorted({x["model"] for x in segment})
            places = sorted({x["place"] for x in segment})
            pairs = defaultdict(set)
            for x in segment:
                pairs[(x["date"], x["place"])].add(x["model"])
            corroboration = max((len(p) for p in pairs.values()), default=0)
            samples = sorted(segment, key=lambda x: x["value"], reverse=THRESHOLDS[kind][2] != "lte")
            strongest = samples[0]
            local = [x for x in segment if x["place"] == "Wentzville"]
            # These are threshold-triggering daily model values, not a storm-total blend.
            local_models = sorted({x["model"] for x in local})
            local_values = [x["value"] for x in local]
            grouped.append({
                "kind": kind, "title": LABELS[kind],
                "start_date": dates[0], "end_date": dates[-1],
                "models": support, "locations": places,
                "same_place_day_support": corroboration,
                "peak": strongest,
                "threshold": {"value": THRESHOLDS[kind][1], "unit": THRESHOLDS[kind][3],
                              "test": THRESHOLDS[kind][2]},
                "wentzville": {
                    "models": local_models, "triggering_samples": len(local_values),
                    "min_triggering_value": min(local_values) if local_values else None,
                    "max_triggering_value": max(local_values) if local_values else None,
                    "median_triggering_value": round(statistics.median(local_values), 3)
                       if local_values else None,
                    "note": "Only threshold-triggering daily forecasts, not a storm total.",
                },
            })
    return sorted(grouped, key=lambda x: (x["start_date"], x["kind"]))


def overlaps(event, item):
    if event["kind"] != item["kind"]:
        return False
    left = dt.date.fromisoformat(event["start_date"])
    right = dt.date.fromisoformat(event["end_date"])
    candidate_left = dt.date.fromisoformat(item["start_date"])
    candidate_right = dt.date.fromisoformat(item["end_date"])
    # Allow two days of forecast-date movement across successive captures.
    return candidate_left <= right + dt.timedelta(days=2) and candidate_right >= left - dt.timedelta(days=2)


def event_id(item, used):
    token = item["kind"] + "-" + item["start_date"].replace("-", "")
    if token not in used:
        return token
    index = 2
    while token + "-" + str(index) in used:
        index += 1
    return token + "-" + str(index)


def upsert(events, item, stamp, used):
    today = parse_time(stamp).astimezone(CT).date().isoformat()
    matches = [v for v in events if v["id"] not in used and
               v["end_date"] >= today and overlaps(v, item)]
    if matches:
        # Prefer the most recently seen case if multiple similar older events exist.
        case = max(matches, key=lambda x: x["last_seen"])
        case["start_date"] = item["start_date"]
        case["end_date"] = item["end_date"]
    else:
        case = {
            "id": event_id(item, {v["id"] for v in events}),
            "kind": item["kind"], "title": item["title"],
            "first_seen": stamp, "last_seen": stamp,
            "start_date": item["start_date"], "end_date": item["end_date"],
            "timeline": [], "observation_status": "not_connected",
            "verification_status": "not_verified",
        }
        events.append(case)
    used.add(case["id"])
    case["last_seen"] = stamp
    case["latest"] = item
    case["timeline"].append({
        "captured_at": stamp, "start_date": item["start_date"],
        "end_date": item["end_date"], "models": item["models"],
        "locations": item["locations"],
        "same_place_day_support": item["same_place_day_support"],
        "peak": item["peak"], "wentzville": item["wentzville"],
    })
    return case


def assign_names(events):
    """Hazard records get a plain descriptive label; only parent events get names."""
    for event in events:
        if not event.get("name"):
            event["name"] = f"{event['title']} {event['start_date']}"


def next_event_name(taken):
    """First name never used before. After the list, two-word pairs of list names."""
    for name in EVENT_NAMES:
        if name not in taken:
            return name
    for first in EVENT_NAMES:
        for second in EVENT_NAMES:
            if first != second and f"{first} {second}" not in taken:
                return f"{first} {second}"
    raise RuntimeError("event names exhausted")


def assess(snapshot, kind, start_date, end_date):
    """Confirmed support out of four sources, not a calibrated probability.
    A negative requires valid below-threshold values across all remaining
    dates and all eight locations. Missing or truncated data is unknown.
    """
    stamp = snapshot["retrieved_at"]
    today = parse_time(stamp).astimezone(CT).date()
    start = max(today, dt.date.fromisoformat(start_date))
    end = dt.date.fromisoformat(end_date)
    if start > end:
        return None
    dates = [(start + dt.timedelta(days=i)).isoformat()
             for i in range((end - start).days + 1)]
    field, threshold, operation, target = THRESHOLDS[kind]
    states = {}
    for model in MODELS:
        hit, complete = False, True
        for place in PLACES:
            sample = (snapshot.get("locations", {}).get(place, {}) or {}).get(model) or {}
            daily, units = sample.get("daily") or {}, sample.get("units") or {}
            by_date = dict(zip(daily.get("time") or [], daily.get(field) or []))
            for date in dates:
                value = screened_daily_value(kind, sample, by_date.get(date), units.get(field), snapshot, place, date)
                if value is None:
                    complete = False
                elif (value >= threshold if operation == "gte" else value <= threshold):
                    hit = True
        states[model] = "supports" if hit else "clear" if complete else "unknown"
    support = sum(s == "supports" for s in states.values())
    unknown = sum(s == "unknown" for s in states.values())
    return {
        "captured_at": stamp, "start_date": start_date, "end_date": end_date,
        "models": states, "supporting_models": support, "unknown_models": unknown,
        "total_models": len(MODELS),
        "support_pct": round(100 * support / len(MODELS), 1) if support or not unknown else None,
        "possible_support_pct": round(100 * (support + unknown) / len(MODELS), 1),
    }


def daily_assessments(snapshot, kind, start_date, end_date):
    """Independent per-day source support; a multi-day hit is not a daily hit."""
    start = dt.date.fromisoformat(start_date)
    end = dt.date.fromisoformat(end_date)
    today = parse_time(snapshot["retrieved_at"]).astimezone(CT).date()
    start = max(start, today)
    out = []
    while start <= end:
        day = start.isoformat()
        result = assess(snapshot, kind, day, day)
        if result is not None:
            out.append(result)
        start += dt.timedelta(days=1)
    return out


# Hourly screening levels are deliberately distinct from daily totals.
HOURLY_RULES = {
    "snow": ("snowfall", .01), "rain": ("rain", .01),
    "showers": ("showers", .01), "precipitation": ("precipitation", .25),
    "wind": ("wind_gusts_10m", 45), "freeze": ("temperature_2m", 32),
    "cold": ("temperature_2m", 10), "heat": ("temperature_2m", 100),
    "cold_stress": ("apparent_temperature", 0), "heat_stress": ("apparent_temperature", 105),
    **{k: ("weather_code", 1) for k in CODE_HITS},
}


def forecast_series(snapshot, kind, start_date, end_date, hourly=False, models=MODELS, source="locations"):
    """Forecast-time series, not capture-time history or observations.

    Quantity: median of per-model regional extrema, using all eight places
    including non-triggering values. Partial regional coverage is excluded
    from quantity; a positive hit still counts towards confirmed support.
    """
    field, threshold, direction, unit = THRESHOLDS[kind]
    if hourly and kind in ANOMALY_KINDS:
        raise ValueError("Daily climatology cannot be used as hourly normals")
    if hourly:
        field, threshold = HOURLY_RULES[kind]
    section, units_key = ("hourly", "hourly_units") if hourly else ("daily", "units")
    start = dt.date.fromisoformat(start_date)
    end = dt.date.fromisoformat(end_date)
    today = parse_time(snapshot["retrieved_at"]).astimezone(CT).date()
    start = max(start, today)
    lookups, covered = {}, {}
    for model in models:
        for place in PLACES:
            sample = (snapshot.get(source, {}).get(place, {}) or {}).get(model) or {}
            series = sample.get(section) or {}
            times = series.get("time") or []
            raw = series.get(field) or []
            # Repeated local wall-clock timestamps during DST are ambiguous.
            counts = defaultdict(int)
            for t in times:
                counts[t] += 1
            lookups[(model, place)] = {
                t: screen_value(kind, v, (sample.get(units_key) or {}).get(field), snapshot, place, t)
                for t, v in zip(times, raw) if counts[t] == 1
            }
            if source != "locations":
                # Short-range runs end mid-day: a daily value only counts as a full day if its hours are all there.
                h = sample.get("hourly") or {}
                n = defaultdict(int)
                for t, v in zip(h.get("time") or [], h.get("temperature_2m") or []):
                    if v is not None:
                        n[t[:10]] += 1
                covered[(model, place)] = {d for d, c in n.items() if c >= 23}
    points = []
    day = start
    while day <= end:
        slots = [day.isoformat()] if not hourly else [
            day.isoformat() + f"T{h:02d}:00" for h in range(24)]
        for slot in slots:
            if hourly:
                local = dt.datetime.fromisoformat(slot)
                if local.replace(tzinfo=CT, fold=0).utcoffset() != local.replace(tzinfo=CT, fold=1).utcoffset():
                    continue  # ambiguous/nonexistent DST wall-clock hour
            states, extremes = {}, []
            for model in models:
                values = [lookups[(model, place)].get(slot) for place in PLACES]
                valid = [v for v in values if v is not None]
                hit = any(v >= threshold if direction == "gte" else v <= threshold for v in valid)
                complete = len(valid) == len(PLACES)
                if source != "locations" and not hourly:
                    complete = complete and all(slot in covered[(model, place)] for place in PLACES)
                states[model] = "supports" if hit else "clear" if complete else "unknown"
                if complete and unit != "signal":
                    extremes.append(max(valid) if direction == "gte" else min(valid))
            n = sum(s == "supports" for s in states.values())
            u = sum(s == "unknown" for s in states.values())
            points.append({"time": slot, "support_pct": round(100*n/len(models), 1) if n or not u else None,
                           "possible_support_pct": round(100*(n+u)/len(models), 1), "unknown_models": u,
                           "supporting_models": n, "quantity": round(statistics.median(extremes), 3) if extremes else None,
                           "quantity_models": len(extremes), "models": states})
        day += dt.timedelta(days=1)
    return {"resolution": "hourly" if hourly else "daily", "threshold": threshold,
            "direction": direction, "unit": unit, "quantity_stat": "regional model-extrema median",
            "captured_at": snapshot["retrieved_at"], "points": points}


def prior_capture(captures):
    """Capture nearest 24 h before the latest and at least 6 h older (as the chip trend in the page)."""
    if not captures:
        return None
    t = parse_time(captures[-1]["retrieved_at"])
    older = [c for c in captures[:-1] if parse_time(c["retrieved_at"]) <= t - dt.timedelta(hours=6)]
    return min(older, key=lambda c: abs(parse_time(c["retrieved_at"]) - (t - dt.timedelta(hours=24))), default=None)


def add_prior(daily, prior):
    """Attach each day's model count from the earlier capture; None where it had no data."""
    if not daily or not prior:
        return daily
    old = {p["time"]: p for p in prior["points"]}
    for p in daily["points"]:
        q = old.get(p["time"])
        p["prior_supporting_models"] = q["supporting_models"] if q else None
        p["prior_unknown_models"] = q["unknown_models"] if q else None
    daily["prior_captured_at"] = prior.get("captured_at")
    return daily


# Wet-weather intensity ladder (owner 2026-12-04): drizzle, rain, heavy rain and thunderstorms are one mode;
# each model gets the single most intense level it shows, so a model can't show drizzle and rain at once.
WET_KINDS = {"drizzle": 1, "rain": 2, "showers": 2, "precipitation": 3, "thunderstorm": 4}
WET_LEVELS = {1: "drizzle", 2: "rain", 3: "heavy_rain", 4: "thunderstorm"}


def model_levels(points_by_kind, models):
    """Per model: (level rank 0-4, unknown) from same-time points of the wet kinds."""
    out = {}
    for model in models:
        rank, known = 0, False
        for kind, p in points_by_kind.items():
            state = (p.get("models") or {}).get(model)
            if state in ("supports", "clear"):
                known = True
            if state == "supports":
                rank = max(rank, WET_KINDS[kind])
        out[model] = (rank, not known)
    return out


def called_level(levels):
    """The most intense level reached by at least half of the models that show any wet weather."""
    wet = sum(r >= 1 for r, _ in levels.values())
    if not wet:
        return 0
    need = (wet + 1) // 2
    return max(r for r in range(1, 5) if sum(lv >= r for lv, _ in levels.values()) >= need)


def wet_point(time, points_by_kind, models, prior_by_kind=None):
    levels = model_levels(points_by_kind, models)
    rank = called_level(levels)
    if rank:
        states = {m: "supports" if r >= rank else "unknown" if unk and r == 0 else "clear" for m, (r, unk) in levels.items()}
    else:
        states = {m: "unknown" if unk else "clear" for m, (r, unk) in levels.items()}
    n = sum(v == "supports" for v in states.values())
    u = sum(v == "unknown" for v in states.values())
    qty = [p["quantity"] for k, p in points_by_kind.items() if k == "precipitation" and p.get("quantity") is not None]
    point = {"time": time, "level": WET_LEVELS.get(rank), "level_rank": rank,
             "support_pct": round(100 * n / len(models), 1), "possible_support_pct": round(100 * (n + u) / len(models), 1),
             "unknown_models": u, "supporting_models": n, "models": states,
             "model_levels": {m: WET_LEVELS.get(r) for m, (r, _) in levels.items()},
             "quantity": qty[0] if qty else None, "quantity_models": len(models) if qty else 0}
    srk = {k: q["short_range"] for k, q in points_by_kind.items() if q.get("short_range", {}).get("models")}
    if srk:  # hourly points carry short-range model states; same ladder, never in the n/4 count
        sl = model_levels(srk, SHORT_MODELS)
        sr_rank = rank or called_level(sl)
        sm = {m: "supports" if sr_rank and r >= sr_rank else "unknown" if unk and r == 0 else "clear"
              for m, (r, unk) in sl.items()}
        point["short_range"] = {"models": sm, "supporting": sum(v == "supports" for v in sm.values()),
                                "unknown": sum(v == "unknown" for v in sm.values()), "total": len(SHORT_MODELS),
                                "level": WET_LEVELS.get(called_level(sl))}
    if prior_by_kind is not None:
        if prior_by_kind:
            old = model_levels(prior_by_kind, models)
            ref = rank or called_level(old) or 1
            point["prior_supporting_models"] = sum(r >= ref for r, _ in old.values())
            point["prior_unknown_models"] = sum(unk and r == 0 for r, unk in old.values())
        else:
            point["prior_supporting_models"] = point["prior_unknown_models"] = None
    return point


def wet_series(series_by_kind, models, prior_by_kind=None, template=None):
    """Combine same-resolution series of the wet kinds into one ladder series."""
    by_time = defaultdict(dict)
    for kind, series in series_by_kind.items():
        for p in (series or {}).get("points", []):
            by_time[p["time"]][kind] = p
    prior_time = defaultdict(dict)
    for kind, series in (prior_by_kind or {}).items():
        for p in (series or {}).get("points", []):
            prior_time[p["time"]][kind] = p
    points = [wet_point(t, by_time[t], models, prior_time.get(t, {}) if prior_by_kind is not None else None)
              for t in sorted(by_time)]
    base = dict(template or {})
    base.update({"unit": "level", "threshold": 1, "direction": "gte", "levels": WET_LEVELS,
                 "quantity_stat": "heavy-rain amount (regional model-extrema median)", "points": points})
    return base


def wet_forecast(snapshot, group, result, prior_snapshot=None):
    start, end = group["start_date"], group["end_date"]
    daily = {k: forecast_series(snapshot, k, start, end) for k in WET_KINDS}
    prior = {k: forecast_series(prior_snapshot, k, start, end) for k in WET_KINDS} if prior_snapshot else None
    out = {"daily": wet_series(daily, MODELS, prior, next(iter(daily.values())))}
    if prior_snapshot:
        out["daily"]["prior_captured_at"] = next(iter(prior.values())).get("captured_at")
    if snapshot.get("short_range"):
        short = {k: forecast_series(snapshot, k, start, end, models=SHORT_MODELS, source="short_range") for k in WET_KINDS}
        sr = {p["time"]: p for p in wet_series(short, SHORT_MODELS)["points"]}
        for p in out["daily"]["points"]:
            q = sr.get(p["time"])
            if q and q["unknown_models"] < len(SHORT_MODELS):
                p["short_range"] = {"models": q["models"], "supporting": q["supporting_models"],
                                    "unknown": q["unknown_models"], "total": len(SHORT_MODELS), "level": q["level"]}
    hourly_ref = next((result[k]["hourly"] for k in WET_KINDS if result.get(k, {}).get("hourly")), None)
    if hourly_ref and hourly_ref.get("points"):
        days = sorted({p["time"][:10] for p in hourly_ref["points"]})
        hs = {k: forecast_series(snapshot, k, days[0], days[-1], hourly=True) for k in WET_KINDS}
        out["hourly"] = wet_series(hs, MODELS, template=hourly_ref)
    else:
        out["hourly"] = None
    nxt = {k: next24(snapshot, k, group) for k in WET_KINDS}
    nxt = {k: v for k, v in nxt.items() if v}
    if nxt:
        out["next24"] = wet_series(nxt, MODELS, template=next(iter(nxt.values())))
    return out


def group_forecast(snapshot, group, modes, prior_snapshot=None):
    if not snapshot:
        return {}
    today = parse_time(snapshot["retrieved_at"]).astimezone(CT).date()
    by_kind = defaultdict(list)
    for m in modes:
        by_kind[m["kind"]].append(m)
    result = {}
    for kind, items in by_kind.items():
        daily = forecast_series(snapshot, kind, group["start_date"], group["end_date"])
        if prior_snapshot:
            add_prior(daily, forecast_series(prior_snapshot, kind, group["start_date"], group["end_date"]))
        mode_start = max(today, min(dt.date.fromisoformat(m["start_date"]) for m in items))
        mode_end = max(dt.date.fromisoformat(m["end_date"]) for m in items)
        hourly = None
        if (kind not in ANOMALY_KINDS and mode_end >= mode_start and (mode_end-mode_start).days <= 1
                and (mode_start-today).days <= 2):
            candidate = forecast_series(snapshot, kind, mode_start.isoformat(), mode_end.isoformat(), hourly=True)
            if any(p["unknown_models"] < len(MODELS) or p["supporting_models"] for p in candidate["points"]):
                hourly = candidate
        if snapshot.get("short_range"):
            short = forecast_series(snapshot, kind, group["start_date"], group["end_date"],
                                    models=SHORT_MODELS, source="short_range")
            by_day = {p["time"]: p for p in short["points"]}
            for p in daily["points"]:
                q = by_day.get(p["time"])
                if q and q["unknown_models"] < len(SHORT_MODELS):
                    p["short_range"] = {"models": q["models"], "supporting": q["supporting_models"],
                                        "unknown": q["unknown_models"], "total": len(SHORT_MODELS)}
        result[kind] = {"daily": daily, "hourly": hourly}
        nxt = next24(snapshot, kind, group)
        if nxt:
            result[kind]["next24"] = nxt
    if any(k in WET_KINDS for k in by_kind):
        result["wet"] = wet_forecast(snapshot, group, result, prior_snapshot)
    return result


def next24(snapshot, kind, group, hours=24):
    """Hourly support for the next `hours` hours from the capture (Central wall-clock), only while the event
    window includes the capture day. Same model rule as the hourly panels; short-range models attached per hour
    as on the daily points (never in the n/4 count). None for daily-only kinds (temperature anomalies)."""
    if kind in ANOMALY_KINDS or kind not in HOURLY_RULES:
        return None
    now = parse_time(snapshot["retrieved_at"]).astimezone(CT)
    today = now.date()
    if not (dt.date.fromisoformat(group["start_date"]) <= today <= dt.date.fromisoformat(group["end_date"])):
        return None
    first = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    last = first + dt.timedelta(hours=hours - 1)
    span = (today.isoformat(), last.date().isoformat())
    series = forecast_series(snapshot, kind, *span, hourly=True)
    keep = {(first + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(hours)}
    series["points"] = [p for p in series["points"] if p["time"] in keep]
    if snapshot.get("short_range"):
        short = forecast_series(snapshot, kind, *span, hourly=True, models=SHORT_MODELS, source="short_range")
        by_hour = {p["time"]: p for p in short["points"]}
        for p in series["points"]:
            q = by_hour.get(p["time"])
            if q and q["unknown_models"] < len(SHORT_MODELS):
                p["short_range"] = {"models": q["models"], "supporting": q["supporting_models"],
                                    "unknown": q["unknown_models"], "total": len(SHORT_MODELS)}
    series["window"] = {"first": first.strftime("%Y-%m-%dT%H:00"), "hours": hours}
    return series if series["points"] else None


def update_assessments(events, captures):
    """Backfill only from retained real captures, then append idempotently."""
    for event in events:
        old = {x["captured_at"]: x for x in event.get("assessments", [])}
        positive = sorted(event.get("timeline", []), key=lambda t: parse_time(t["captured_at"]))
        for capture in captures:
            stamp = capture["retrieved_at"]
            if stamp in old:
                continue
            eligible = [x for x in positive if parse_time(x["captured_at"]) <= parse_time(stamp)]
            if not eligible:
                continue
            window = eligible[-1]
            point = assess(capture, event["kind"], window["start_date"], window["end_date"])
            if point is not None:
                old[stamp] = point
        event["assessments"] = sorted(old.values(), key=lambda t: parse_time(t["captured_at"]))


MAX_GROUP_DAYS = 2          # owner 2026-12-13 (was 5): a longer system becomes two named events
LOCK_LEAD_DAYS = 2          # owner 2026-12-13: from 2 days before its start, an event's dates can only shrink


def span_days(start, end):
    return (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1


# One-time owner renames, keyed by group id. The name is that event's own former name, so nothing is reused;
# the replaced name moves into former_names and the new name then carries forward on its own.
OWNER_RENAMES = {"event-precipitation-20261207": "Iris"}  # owner 2026-12-04: restore the event's original name


def group_events(summaries, previous=(), retired=()):
    """Date-overlap parent events; hazard records remain independent.

    Keep the previous parent identity when its members still overlap in time.
    If a window splits, the component containing the original primary mode
    keeps the name. Overlap is a regional association, not proof of a single
    physical weather system.

    Names come from EVENT_NAMES and are never reused: `retired` holds every
    name handed out before. A legacy repeat name ("Birch 2") is replaced once
    by a fresh name and kept in former_names.
    """
    components = []
    for item in sorted((m for m in summaries if m["kind"] not in CONTEXT_ONLY_KINDS | NO_GROUP_KINDS),
                       key=lambda x: (x["start_date"], x["end_date"], x["id"])):
        # New group on a gap, or when joining would stretch the group past MAX_GROUP_DAYS (owner 2026-12-04:
        # chained overlaps had grown one "event" to nearly two weeks).
        if (not components or item["start_date"] > components[-1]["end_date"]
                or span_days(components[-1]["start_date"], max(components[-1]["end_date"], item["end_date"]))
                > MAX_GROUP_DAYS):
            components.append({"start_date": item["start_date"], "end_date": item["end_date"], "modes": []})
        comp = components[-1]
        comp["modes"].append(item)
        comp["end_date"] = min(max(comp["end_date"], item["end_date"]), _day(comp["start_date"], MAX_GROUP_DAYS - 1))
    bridges = sorted((m for m in summaries if m["kind"] in NO_GROUP_KINDS and m["kind"] not in CONTEXT_ONLY_KINDS),
                     key=lambda x: (x["start_date"], x["end_date"], x["id"]))
    touches = lambda m, c: m["start_date"] <= c["end_date"] and m["end_date"] >= c["start_date"]
    # Non-hazard modes ride along with the event they touch; they never link two events (owner 2026-12-13).
    for comp in components:
        comp["modes"] += [m for m in bridges if touches(m, comp)]

    # Name stability (owner 2026-12-04): a previous identity goes to the component sharing the most forecast
    # modes with it (ties: earlier start), not to whichever merged group was first seen.
    def overlap(c):
        ids = {m["id"] for m in c["modes"]}
        return max((len(ids.intersection(g["mode_ids"])) for g in previous), default=0)
    components.sort(key=lambda c: (-overlap(c), c["modes"][0]["start_date"]))
    used = set()
    reserved_names = set(retired) | {g["name"] for g in previous}
    reserved_names |= {n for g in previous for n in g.get("former_names", [])}
    reserved_ids = {g["id"] for g in previous}
    groups = []
    for comp in components:
        modes = comp["modes"]
        member_ids = {m["id"] for m in modes}
        matches = [g for g in previous if g["id"] not in used
                   and member_ids.intersection(g["mode_ids"])]
        primary = min(modes, key=lambda m: (m["kind"] in NO_GROUP_KINDS, m["first_seen"],
                      m["priority"] == "routine", m["kind"] != "snow", m["id"]))
        prior = min(matches, key=lambda g: (-len(member_ids.intersection(g["mode_ids"])),
                                            g["first_seen"], g["id"])) if matches else None
        matches = [prior] if prior else []          # other overlapping groups keep their own identity
        if prior:
            gid, name = prior["id"], prior["name"]
            primary_id = prior["primary_mode_id"]
            if primary_id not in member_ids:
                primary_id = primary["id"]
            if REPEAT_NAME.search(name):
                name = next_event_name(reserved_names)
            if OWNER_RENAMES.get(gid) in {prior["name"], *prior.get("former_names", [])}:
                name = OWNER_RENAMES[gid]
        else:
            # A split or new event gets a never-used name and a fresh ID.
            name = next_event_name(reserved_names)
            gid = "event-" + primary["id"]
            n = 2
            while gid in reserved_ids:
                gid = "event-" + primary["id"] + "-group-" + str(n)
                n += 1
            primary_id = primary["id"]
        used.add(gid)
        used.update(g["id"] for g in matches)
        reserved_names.add(name)
        reserved_ids.add(gid)
        statuses = {m["status"] for m in modes}
        status = ("in_latest_capture" if "in_latest_capture" in statuses else
                  "not_in_latest_capture" if "not_in_latest_capture" in statuses else
                  "forecast_window_passed")
        former = set()
        for g in matches:
            former.add(g["name"])
            former.update(g.get("former_names", []))
        former.discard(name)
        groups.append({
            "id": gid, "name": name, "primary_mode_id": primary_id,
            "mode_ids": sorted(member_ids),
            "former_names": sorted(former),
            "start_date": comp["start_date"],           # drizzle members never stretch the dates
            "end_date": comp["end_date"],
            "first_seen": min(m["first_seen"] for m in modes),
            "last_seen": max(m["last_seen"] for m in modes),
            "status": status,
            "priority": "notable" if any(m["priority"] == "notable" for m in modes) else "routine",
        })
    return sorted(groups, key=lambda g: (g["start_date"], g["end_date"], g["id"]))


# Owner 2026-12-11: "storm system names/time frames need to hold". Each run used to regroup every mode from
# scratch, so two named groups could merge and later split under a brand-new name (Oriole -> Hickory -> Jay),
# fresh one-day names appeared beside existing groups, and windows jittered as single modes moved a day.
NEW_GROUP_CONFIRM_LEAD_DAYS = 3     # a new group starting this many days out must show in 2 captures in a row
WINDOW_CONFIRM_RUNS = 2             # a named group's dates change only when 2 captures in a row agree
RELEASE_GAP_DAYS = 2                # a member mode that drifts this far from its group's dates is let go


def _day(d, n=0):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat()


def fit_window(members, prefer, anchor=None):
    """The MAX_GROUP_DAYS-day window holding the most members (ties: nearest to `prefer`).

    With an `anchor` mode, only windows that include the anchor are considered: an event stays with the hazard
    it was first named for, and other hazards that no longer fit split off (owner 2026-12-13)."""
    starts = sorted({m["start_date"] for m in members} | {prefer} | {_day(m["end_date"], 1 - MAX_GROUP_DAYS) for m in members})
    if anchor is not None:
        prefer = anchor["start_date"]
        starts = [d for d in starts if d <= anchor["end_date"] and _day(d, MAX_GROUP_DAYS - 1) >= anchor["start_date"]] or [prefer]
    def score(s0):
        e0 = _day(s0, MAX_GROUP_DAYS - 1)
        hits = sum(m["start_date"] <= e0 and m["end_date"] >= s0 for m in members)
        return (-hits, abs((dt.date.fromisoformat(s0) - dt.date.fromisoformat(prefer)).days), s0)
    s0 = min(starts, key=score)
    return s0, _day(s0, MAX_GROUP_DAYS - 1)


def stabilize_groups(summaries, previous, retired, today, pending=(), capture=None):
    """Group modes with sticky identities. Returns (groups, pending_candidates).

    - A mode already in a named group stays in that group (it is let go only if its dates drift more than
      RELEASE_GAP_DAYS from the group's window). Named groups never merge with each other.
    - A new mode joins the named group whose window it overlaps most, if the span stays within MAX_GROUP_DAYS.
    - Leftover modes form new groups (the original date-overlap rules). A new group that starts
      NEW_GROUP_CONFIRM_LEAD_DAYS or more days out is held back until it appears in two captures in a row.
    - A named group's start/end dates change only once WINDOW_CONFIRM_RUNS captures in a row agree on the
      new dates. Non-hazard modes never stretch dates. From LOCK_LEAD_DAYS before its start, an event's dates
      can only shrink. No event spans more than MAX_GROUP_DAYS.
    """
    previous = [g for g in previous if g.get("mode_ids")]
    if not previous:
        return group_events(summaries, (), retired), []
    modes = {m["id"]: m for m in summaries if m["kind"] not in CONTEXT_ONLY_KINDS}
    core = {k: m for k, m in modes.items() if m["kind"] not in NO_GROUP_KINDS}
    drizzle = [m for m in modes.values() if m["kind"] in NO_GROUP_KINDS]
    touches = lambda m, a, b: m["start_date"] <= b and m["end_date"] >= a
    anchors, owner = [], {}
    for g in sorted(previous, key=lambda g: (g["start_date"], g["id"])):
        a = {k: v for k, v in g.items() if k != "forecast_modes"}
        mine = [core[mid] for mid in g["mode_ids"] if mid in core and mid not in owner]
        near = [m for m in mine if touches(m, _day(g["start_date"], -RELEASE_GAP_DAYS),
                                           _day(g["end_date"], RELEASE_GAP_DAYS))]
        a["members"] = near or mine     # if the whole group moved, it moves together and keeps its name
        if a["members"]:
            # The event's anchor is its longest-tracked hazard (ties: the one nearest the shown dates).
            gap = lambda m: abs((dt.date.fromisoformat(m["start_date"]) - dt.date.fromisoformat(g["start_date"])).days)
            anchor = min(a["members"], key=lambda m: (m["first_seen"], gap(m), m["id"]))
            ws, we = fit_window(a["members"], g["start_date"], anchor)
            a["members"] = [m for m in a["members"] if m["start_date"] <= we and m["end_date"] >= ws]
        owner.update((m["id"], a["id"]) for m in a["members"])
        anchors.append(a)
    orphans = sorted((m for k, m in core.items() if k not in owner),
                     key=lambda m: (m["start_date"], m["end_date"], m["id"]))
    leftover = []
    for m in orphans:
        def shared(a):
            lo, hi = max(m["start_date"], a["start_date"]), min(m["end_date"], a["end_date"])
            return (dt.date.fromisoformat(hi) - dt.date.fromisoformat(lo)).days + 1 if lo <= hi else 0
        fits = [a for a in anchors if a["members"] and shared(a) > 0 and span_days(
            min(a["start_date"], m["start_date"]), max(a["end_date"], m["end_date"])) <= MAX_GROUP_DAYS]
        if fits:
            best = max(fits, key=lambda a: (shared(a), -len(a["members"]), a["id"]))
            best["members"].append(m)
        else:
            leftover.append(m)
    reserved_names = set(retired) | {n for g in previous for n in [g["name"], *g.get("former_names", [])]}
    reserved_ids = {g["id"] for g in previous}
    # A rerun on the same capture is not a second sighting.
    pending_ids = [set(p.get("mode_ids", [])) for p in pending if capture is None or p.get("capture") != capture]
    carried = [p for p in pending if capture is not None and p.get("capture") == capture]
    fresh, held = [], []
    for g in group_events(leftover + drizzle, (), reserved_names):
        core_ids = {mid for mid in g["mode_ids"] if mid in core and mid not in owner}
        if not core_ids:
            continue
        lead = (dt.date.fromisoformat(g["start_date"]) - today).days
        seen_before = any(core_ids & p for p in pending_ids)
        if lead >= NEW_GROUP_CONFIRM_LEAD_DAYS and not seen_before:
            held.append({"mode_ids": sorted(core_ids), "start_date": g["start_date"], "end_date": g["end_date"],
                         "capture": next((p["capture"] for p in carried if core_ids & set(p["mode_ids"])), capture)})
            continue
        gid, n = g["id"], 2
        while gid in reserved_ids:
            gid = g["id"].split("-group-")[0] + "-group-" + str(n)
            n += 1
        name = g["name"] if g["name"] not in reserved_names else next_event_name(reserved_names)
        reserved_ids.add(gid)
        reserved_names.add(name)
        fresh.append({"id": gid, "name": name, "primary_mode_id": g["primary_mode_id"], "former_names": [],
                      "members": [core[mid] for mid in sorted(core_ids)],
                      "start_date": g["start_date"], "end_date": g["end_date"], "new": True})
    groups = []
    for a in anchors + fresh:
        members = a["members"]
        if members:
            raw = (min(m["start_date"] for m in members), max(m["end_date"] for m in members))
            if span_days(*raw) > MAX_GROUP_DAYS:          # one long mode never stretches an event past the cap
                ws, we = fit_window(members, a["start_date"])
                raw = (max(ws, raw[0]), min(we, raw[1]))
        else:
            raw = (a["start_date"], a["end_date"])
        start, end, pending_window = raw[0], raw[1], None
        if not a.get("new") and members:
            shown = (a["start_date"], a["end_date"])
            if (dt.date.fromisoformat(shown[0]) - today).days <= LOCK_LEAD_DAYS:
                # Close in, dates can only shrink: never grow or slide (owner 2026-12-13).
                lo, hi = max(raw[0], shown[0]), min(raw[1], shown[1])
                raw = (lo, hi) if lo <= hi else shown
                start, end = raw
            if raw != shown and span_days(*shown) > MAX_GROUP_DAYS:
                pass                                       # an over-long window is cut back at once, no wait
            elif raw != shown:
                before = a.get("pending_window") or {}
                same = (before.get("start_date"), before.get("end_date")) == raw
                if same and capture is not None and before.get("capture") == capture:
                    runs = before.get("runs", 1)          # a rerun on the same capture is not a second sighting
                else:
                    runs = before.get("runs", 0) + 1 if same else 1
                if runs < WINDOW_CONFIRM_RUNS:
                    start, end = shown
                    pending_window = {"start_date": raw[0], "end_date": raw[1], "runs": runs,
                                      "capture": before.get("capture") if same and runs == before.get("runs") else capture}
        if not members:
            continue      # every member is gone from the catalog; nothing left to show
        all_modes = members + [m for m in drizzle if touches(m, start, end)]
        ids = {m["id"] for m in all_modes}
        statuses = {m["status"] for m in all_modes}
        primary_id = a.get("primary_mode_id") if a.get("primary_mode_id") in ids else min(
            all_modes, key=lambda m: (m["kind"] in NO_GROUP_KINDS, m["first_seen"], m["id"]))["id"]
        group = {
            "id": a["id"], "name": a["name"], "primary_mode_id": primary_id, "mode_ids": sorted(ids),
            "former_names": sorted(a.get("former_names", [])), "start_date": start, "end_date": end,
            "first_seen": min(m["first_seen"] for m in all_modes),
            "last_seen": max(m["last_seen"] for m in all_modes),
            "status": ("in_latest_capture" if "in_latest_capture" in statuses else
                       "not_in_latest_capture" if "not_in_latest_capture" in statuses else
                       "forecast_window_passed"),
            "priority": "notable" if any(m["priority"] == "notable" for m in all_modes) else "routine",
        }
        if end < today.isoformat():
            group["status"] = "forecast_window_passed"
        if pending_window:
            group["pending_window"] = pending_window
        groups.append(group)
    groups.sort(key=lambda g: (g["start_date"], g["end_date"], g["id"]))
    # Two named groups never claim the same day: the earlier group keeps a shared day, unless that would swallow
    # the later group whole; then the earlier group ends the day before the later one starts.
    # Owner 2026-12-18 ("need to dedup"): when trimming would erase one of them (same start, one inside the other),
    # the two are the same weather: merge them. The older name (and its ID) stays; the other becomes a former name.
    prev, merged = None, set()
    for g in groups:
        if g["status"] == "forecast_window_passed":
            continue
        if prev and g["start_date"] <= prev["end_date"]:
            if _day(prev["end_date"], 1) <= g["end_date"]:
                g["start_date"] = _day(prev["end_date"], 1)
            elif _day(g["start_date"], -1) >= prev["start_date"]:
                prev["end_date"] = _day(g["start_date"], -1)
            else:
                keep, gone = sorted((prev, g), key=lambda x: (x["first_seen"], x["id"]))
                keep.update({
                    "start_date": prev["start_date"], "end_date": prev["end_date"],
                    "mode_ids": sorted(set(keep["mode_ids"]) | set(gone["mode_ids"])),
                    "former_names": sorted((set(keep["former_names"]) | set(gone["former_names"])
                                            | {gone["name"]}) - {keep["name"]}),
                    "first_seen": min(keep["first_seen"], gone["first_seen"]),
                    "last_seen": max(keep["last_seen"], gone["last_seen"]),
                    "priority": "notable" if "notable" in (keep["priority"], gone["priority"]) else "routine",
                })
                if gone["status"] == "in_latest_capture":
                    keep["status"] = "in_latest_capture"
                keep.pop("pending_window", None)
                merged.add(id(gone))
                prev = keep
                continue
        if not prev or g["end_date"] > prev["end_date"]:
            prev = g
    groups = [g for g in groups if id(g) not in merged]
    return sorted(groups, key=lambda g: (g["start_date"], g["end_date"], g["id"])), held


def main():
    history = read_json(DATA / "history.json", [])
    if not isinstance(history, list):
        raise ValueError("data/history.json must contain a list")
    captures = sorted((s for s in history if isinstance(s, dict) and s.get("retrieved_at")),
                      key=lambda x: x["retrieved_at"])
    prior = read_json(DEST / "catalog.json", {})
    if prior and prior.get("schema") != SCHEMA:
        raise ValueError("Unsupported existing event catalog schema")
    events = prior.get("events", [])
    processed = set(prior.get("processed_captures", []))
    if not isinstance(events, list):
        raise ValueError("Corrupt event catalog")
    climate = read_json(DEST / "climatology.json", {})
    climate_ready = bool(climate.get("places")) and climate.get("period") == "1991-2020"
    for capture in captures:
        if climate_ready:
            capture["climatology"] = climate
    anomaly_processed = set(prior.get("anomaly_processed_captures", []))
    new_count = 0
    for capture in captures:
        stamp = capture["retrieved_at"]
        if stamp in processed:
            if not climate_ready or capture is not captures[-1] or stamp in anomaly_processed:
                continue
            per_capture_ids = set()
            for item in captured_signals(capture):
                if item["kind"] in ANOMALY_KINDS:
                    upsert(events, item, stamp, per_capture_ids)
            anomaly_processed.add(stamp)
            continue
        per_capture_ids = set()
        for item in captured_signals(capture):
            upsert(events, item, stamp, per_capture_ids)
        if climate_ready:
            anomaly_processed.add(stamp)
        processed.add(stamp)
        new_count += 1

    assign_names(events)
    update_assessments(events, captures)
    latest_stamp = captures[-1]["retrieved_at"] if captures else None
    now = dt.datetime.now(UTC)
    today = now.astimezone(CT).date()
    summarized = []
    for event in events:
        if not event.get("timeline") or event["kind"] in CONTEXT_ONLY_KINDS:
            continue
        seen_latest = event["last_seen"] == latest_stamp
        ended = dt.date.fromisoformat(event["end_date"]) < today
        status = ("forecast_window_passed" if ended else
                  "in_latest_capture" if seen_latest else "not_in_latest_capture")
        item = event["latest"]
        start = dt.date.fromisoformat(event["start_date"])
        summary = {
            "id": event["id"], "kind": event["kind"], "title": event["title"],
            "name": event["name"],
            "priority": "routine" if event["kind"] in ROUTINE_KINDS else "notable",
            "assessments": event["assessments"][-60:],
            "daily_assessments": daily_assessments(captures[-1], event["kind"],
                    event["start_date"], event["end_date"]) if captures else [],
            "start_date": event["start_date"], "end_date": event["end_date"],
            "first_seen": event["first_seen"], "last_seen": event["last_seen"],
            "snapshots_seen": len(event["timeline"]), "status": status,
            "lead_days": (start - today).days,
            "models": item["models"], "locations": item["locations"],
            "same_place_day_support": item["same_place_day_support"],
            "peak": item["peak"], "threshold": item["threshold"],
            "wentzville": item["wentzville"],
            "observation_status": event["observation_status"],
            "verification_status": event["verification_status"],
            "source": "Open-Meteo stitched daily guidance, not model-cycle provenance",
        }
        summarized.append(summary)
    summarized.sort(key=lambda x: (x["status"] != "in_latest_capture",
                                   x["status"] == "forecast_window_passed",
                                   max(0, x["lead_days"]), -x["same_place_day_support"],
                                   -x["snapshots_seen"]))
    retired = set(prior.get("retired_names", [])) | {
        n for g in prior.get("event_groups", []) for n in [g["name"], *g.get("former_names", [])]}
    groups, pending_groups = stabilize_groups(summarized, prior.get("event_groups", []), retired, today,
                                              prior.get("pending_groups", []), latest_stamp)
    retired |= {n for g in groups for n in [g["name"], *g["former_names"]]}
    visible_groups = [g for g in groups if g["status"] != "forecast_window_passed"] + sorted(
        (g for g in groups if g["status"] == "forecast_window_passed"),
        key=lambda g: g["end_date"], reverse=True)[:40]
    visible_modes = {mid for g in visible_groups for mid in g["mode_ids"]}
    by_id = {m["id"]: m for m in summarized}
    earlier = prior_capture(captures)
    for group in visible_groups:
        if group["status"] != "forecast_window_passed":
            group["forecast_modes"] = group_forecast(
                captures[-1] if captures else None, group,
                [by_id[mid] for mid in group["mode_ids"]], earlier)
    catalog = {
        "event_groups": groups, "pending_groups": pending_groups, "retired_names": sorted(retired),
        "schema": SCHEMA, "updated_at": now.isoformat(),
        "processed_captures": sorted(processed), "anomaly_processed_captures": sorted(anomaly_processed), "events": events,
    }
    latest_age = ((now - parse_time(latest_stamp)).total_seconds()/3600
                  if latest_stamp else None)
    index = {
        "schema": SCHEMA, "generated_at": now.isoformat(),
        "source_latest_capture": latest_stamp,
        "capture_age_hours": round(latest_age, 2) if latest_age is not None else None,
        "capture_count_processed": len(processed),
        "climatology": {"status": "available" if climate_ready else "unavailable",
                        "period": "1991-2020", "sigma_trigger": 2,
                        "places": climate.get("places", {}) if climate_ready else {}},
        "status": "current" if latest_age is not None and latest_age < 12 else "stale",
        "screening_rules": {k: {"field": v[0], "threshold": v[1], "unit": v[3],
                                "direction": v[2]} for k, v in THRESHOLDS.items()
                            if k not in CONTEXT_ONLY_KINDS},
        "limitations": [
            "Research screening signals, not official NWS alerts or calibrated probabilities.",
            "Support percent counts confirmed sources out of four. Zero requires four clear sources.",
            "Daily deterministic stitched forecasts; model initialization not identified.",
            "Temperature anomaly modes compare daily highs/lows with nearest NOAA station normals, not hourly normals. Absolute extreme screens remain.",
            "Weather-code signals describe the most severe coded daily condition, not every hazard.",
            "Thunderstorm signals are not severe, tornado, hail, or damaging-wind probabilities; flooding requires dedicated hydrologic evidence.",
            "Forecast history is not ground truth; no model skill verdict without observations.",
            "15-day GFS is the longest available collector input. No 17–21 day detection.",
        ],
        "event_groups": visible_groups,
        "events": [x for x in summarized if x["id"] in visible_modes],
    }
    # Never destroy existing event history if no fresh capture is available.
    if captures or not (DEST / "index.json").exists():
        write_json(DEST / "catalog.json", catalog)
        write_json(DEST / "index.json", index)
    print("StormLab pattern watch: processed %s new captures; %s events; %s active signals"
          % (new_count, len(events), sum(x["status"] == "in_latest_capture" for x in summarized)))


if __name__ == "__main__":
    main()
