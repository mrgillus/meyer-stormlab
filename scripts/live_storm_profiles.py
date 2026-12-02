"""Research-only operational GEFS profile intake; no model promotion."""
import datetime as dt
import json
import math
from pathlib import Path

STEPS = (12, 24, 36, 48, 60, 72)

def validate(decoded, date, lead, units, bounds, count):
    if (decoded["data_date"], decoded["data_time"], decoded["end_step"]) != (int(date), 0, lead):
        raise ValueError("Wrong initialization or lead")
    if decoded["units"] not in units:
        raise ValueError("Unexpected units: " + decoded["units"])
    values = decoded["values"]
    if len(values) != count or not all(math.isfinite(v) and bounds[0] <= v <= bounds[1] for v in values):
        raise ValueError("Invalid profile values")
    return list(values)

def extract(date, members, points, sources, records, decode):
    rows, errors = [], []
    for member in members:
        for lead in STEPS:
            for field, (_, var, level, units, bounds) in sources.items():
                try:
                    for part in ("a", "b"):
                        try:
                            url, index = records(date, member, lead, part)
                        except Exception:
                            if part == "a":
                                continue
                            raise
                        matches = [r for r in index if r[2][3:6] == [var, level, f"{lead} hour fcst"] or
                                   tuple(r[2][3:6]) == (var, level, f"{lead} hour fcst")]
                        if len(matches) > 1:
                            raise ValueError("Ambiguous index")
                        if matches:
                            d = decode(url, matches[0], points)
                            values = validate(d, date, lead, units, bounds, len(points))
                            rows.append(dict(member=member, step_hours=lead, field=field,
                                             units=units[0], values=values, source=url, resolution_degrees=0.5))
                            break
                    else:
                        raise ValueError("Missing field")
                except Exception as e:
                    errors.append(dict(member=member, step_hours=lead, field=field, error=str(e)))
    return dict(rows=rows, errors=errors, complete=len(rows)==len(members)*len(STEPS)*len(sources))

def main():
    import regional_live as live
    import gefs_station_profiles as historical
    import storm_blend as storm
    now = dt.datetime.now(dt.timezone.utc)
    date = (now-dt.timedelta(hours=8)).strftime("%Y%m%d")
    towns = [p for p in storm.POINTS if p["kind"] == "town"]
    points = [(p["lat"], p["lon"]) for p in towns]
    if not points:
        raise ValueError("No town points")
    result = extract(date, live.MEMBERS, points, historical.SOURCES, live.records, live.src.decode)
    result.update(initialization_utc=date+"T00Z", generated_at=now.isoformat(),
                  points=[dict(name=p["name"], lat=p["lat"], lon=p["lon"]) for p in towns],
                  members=list(live.MEMBERS), research_only=True, operational_ready=False)
    Path("live-profile-pilot.json").write_text(json.dumps(result, allow_nan=False))
    print("Profile rows", len(result["rows"]), "errors", len(result["errors"]))
    if not result["complete"]:
        raise SystemExit("Incomplete profile intake; no inference permitted")

if __name__ == "__main__":
    main()
