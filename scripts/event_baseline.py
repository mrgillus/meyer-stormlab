"""Baseline: how well the four deterministic models' event-watch calls verify.

Plan step 2 (ML_ROADMAP.md, "ML in the event watch: plan"). Descriptive only;
this is the bar any ML model must later beat. Design fixed before running:

Forecasts
  The archived forecast captures in data/snapshots/YYYY-MM/*.json (add-only).
  One capture per Central-time capture date: the latest of that date.
  For each mode and each valid day D on or after the capture date, the
  per-model call is event_watch.assess(snapshot, kind, D, D): exactly the rule
  behind the page's daily model counts (a model "supports" if it crosses the
  mode's threshold at any of the eight places). Lead = D - capture date, in
  days, bucketed 0-1, 2-3, 4-7, 8-15.

Observations
  data/asos_observed/live_daily.csv.gz (7 ASOS stations, Central-time days),
  plus the historical daily.csv.gz where dates overlap. A region-day is scored
  only if at least MIN_STATIONS stations have complete records; it is "observed"
  if any complete station observed the mode (the analogue of the any-place rule).
  Region-days with too few complete stations are missing, never "no".

Modes scored (model rule -> observed rule)
  rain, precipitation, wind, thunderstorm, fog, drizzle, ice, light_snow  -> same-named ASOS mode
  freeze -> min temp <= 32 F; cold -> min temp <= 10 F; heat -> max temp >= 100 F (any station)
  Not scored: snow >= 2 in (no hourly snowfall; GHCN event totals cover it), showers
  (no distinct observed analogue), temperature anomalies and apparent-temperature
  modes (need normals / humidity work first).

Label-rule variant (added 2026-12-02 with the step-3 design, before any ML result):
  "fixed6_min5" uses only KSTL, KSUS, KBLV, KSET, KALN, KCPS and needs at least
  5 of them complete, the label rule ML will be trained and judged on. The
  original rule (any of 7 stations, at least 4 complete) stays as "scores" and
  as "any7_min4".

Scores per mode x lead bucket, for each model (unknown calls excluded) and for
consensus "at least k of 4 models support" (k = 1..4; only when all four models
have a call): hits, misses, false alarms, correct negatives, POD, FAR, CSI,
frequency bias, observed base rate. Counts are tiny at first and grow daily;
nothing here is displayed or used to tune anything.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import json
from collections import defaultdict
from pathlib import Path
import event_watch as W

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = ROOT / "data/snapshots"
OBS = [ROOT / "data/asos_observed/daily.csv.gz", ROOT / "data/asos_observed/live_daily.csv.gz"]
OUT = ROOT / "data/event_baseline"
MIN_STATIONS = 4
STEP3_STATIONS = ("KSTL", "KSUS", "KBLV", "KSET", "KALN", "KCPS")
LABEL_RULES = {"any7_min4": (None, MIN_STATIONS), "fixed6_min5": (STEP3_STATIONS, 5)}
MODELS = W.MODELS
BUCKETS = ((0, 1), (2, 3), (4, 7), (8, 15))
DIRECT = ("rain", "precipitation", "wind", "thunderstorm", "fog", "drizzle", "ice", "light_snow")
TEMP = {"freeze": ("tmin_f", lambda v: v <= 32), "cold": ("tmin_f", lambda v: v <= 10),
        "heat": ("tmax_f", lambda v: v >= 100)}
MODES = DIRECT + tuple(TEMP)


def truthy(v):
    return {"True": True, "False": False}.get(v, v)


def observed_region(stations=None, min_stations=MIN_STATIONS):
    """{(mode, date): bool} for region-days with enough complete stations (optionally a fixed set)."""
    by_day = defaultdict(dict)
    for path in OBS:
        if not path.exists():
            continue
        with gzip.open(path, "rt") as f:
            for r in csv.DictReader(f):
                if truthy(r["complete"]) is True and (stations is None or r["station"] in stations):
                    by_day[r["date"]][r["station"]] = r      # live file read last: it wins on overlap
    out = {}
    for day, stations in by_day.items():
        if len(stations) < min_stations:
            continue
        rows = stations.values()
        for m in DIRECT:
            out[(m, day)] = any(truthy(r[m]) is True for r in rows)
        for m, (field, rule) in TEMP.items():
            vals = [float(r[field]) for r in rows if r[field] not in ("", None)]
            if len(vals) >= min_stations:
                out[(m, day)] = any(rule(v) for v in vals)
    return out


def captures():
    """Latest snapshot per Central-time capture date."""
    best = {}
    for p in sorted(SNAPSHOTS.glob("*/*.json")):
        s = json.loads(p.read_text())
        if not s.get("retrieved_at") or not s.get("locations"):
            continue
        day = W.parse_time(s["retrieved_at"]).astimezone(W.CT).date()
        if day not in best or s["retrieved_at"] > best[day][0]["retrieved_at"]:
            best[day] = (s, p.relative_to(ROOT).as_posix())
    return best


def bucket(lead):
    return next((f"{a}-{b}" for a, b in BUCKETS if a <= lead <= b), None)


def calls(caps):
    """Rows: capture date, valid date, lead, mode, per-model status."""
    rows = []
    for cday, (snap, src) in sorted(caps.items()):
        days = snap["locations"][next(iter(snap["locations"]))][MODELS[0]]["daily"]["time"]
        for d in days:
            lead = (dt.date.fromisoformat(d) - cday).days
            if lead < 0 or bucket(lead) is None:
                continue
            for mode in MODES:
                a = W.assess(snap, mode, d, d)
                if a is None:
                    continue
                rows.append(dict(capture_date=cday.isoformat(), source=src, valid=d, lead=lead, mode=mode,
                                 models={m: a["models"].get(m, "unknown") for m in MODELS}))
    return rows


def scores(pairs):
    """pairs: [(forecast_yes, observed_yes)]."""
    h = sum(f and o for f, o in pairs)
    m = sum(o and not f for f, o in pairs)
    fa = sum(f and not o for f, o in pairs)
    cn = sum(not f and not o for f, o in pairs)
    r = lambda a, b: round(a / b, 3) if b else None
    return dict(n=len(pairs), hits=h, misses=m, false_alarms=fa, correct_negatives=cn,
                pod=r(h, h + m), far=r(fa, h + fa), csi=r(h, h + m + fa), bias=r(h + fa, h + m),
                base_rate=r(h + m, len(pairs)))


def score_report(rows, obs):
    scored = [dict(r, observed=obs[(r["mode"], r["valid"])]) for r in rows if (r["mode"], r["valid"]) in obs]
    report = {}
    for mode in MODES:
        report[mode] = {}
        for a, b in BUCKETS:
            key = f"{a}-{b}"
            rr = [r for r in scored if r["mode"] == mode and a <= r["lead"] <= b]
            if not rr:
                continue
            entry = {m: scores([(r["models"][m] == "supports", r["observed"]) for r in rr
                                if r["models"][m] in ("supports", "clear")]) for m in MODELS}
            full = [r for r in rr if all(r["models"][m] in ("supports", "clear") for m in MODELS)]
            for k in range(1, 5):
                entry[f"at_least_{k}_of_4"] = scores([(sum(r["models"][m] == "supports" for m in MODELS) >= k,
                                                       r["observed"]) for r in full])
            report[mode][key] = entry
    return scored, report


def main():
    caps = captures()
    rows = calls(caps)
    by_rule = {}
    for rule, (stations, need) in LABEL_RULES.items():
        o = observed_region(stations, need)
        sc, rep = score_report(rows, o)
        by_rule[rule] = dict(stations=list(stations) if stations else "all 7", min_complete=need,
                             observed_region_days=len({d for _, d in o}), scored_calls=len(sc), scores=rep)
    obs = observed_region()
    scored, report = score_report(rows, obs)
    OUT.mkdir(parents=True, exist_ok=True)
    out = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), design=__doc__.strip(),
               captures_used=[dict(capture_date=k.isoformat(), source=v[1], retrieved_at=v[0]["retrieved_at"])
                              for k, v in sorted(caps.items())],
               observed_region_days=len({d for _, d in obs}), scored_calls=len(scored),
               valid_dates_scored=sorted({r["valid"] for r in scored}), min_stations=MIN_STATIONS,
               scores=report, scores_by_label_rule=by_rule, notes=["Descriptive baseline; not displayed; samples are small and grow daily.",
                                     "Models use eight town grid points; observations use seven ASOS stations."])
    (OUT / "report.json").write_text(json.dumps(out, indent=1, allow_nan=False) + "\n")
    return out


if __name__ == "__main__":
    r = main()
    print("captures", len(r["captures_used"]), "scored calls", r["scored_calls"], "dates", r["valid_dates_scored"])
    for mode, by in r["scores"].items():
        for b, e in by.items():
            c = e["at_least_1_of_4"]
            print(f"{mode:13s} {b:5s} n={c['n']:3d} base={c['base_rate']} | >=1: csi {c['csi']} pod {c['pod']} far {c['far']}"
                  f" | >=2: csi {e['at_least_2_of_4']['csi']} | >=3: csi {e['at_least_3_of_4']['csi']} | 4/4: csi {e['at_least_4_of_4']['csi']}")
