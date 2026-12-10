"""Q16 step 3: per-model storm-total snow scores (ML_ROADMAP "Q16 design", "step 1", "step 2").

Reads the add-only pull on archive/q16-data ($Q16_DATA). Writes data/q16/score.json once.

Observed storms: per station, GHCN-Daily PRCP (value >= 0, no quality flag, measurement flag not P/A,
tenths of mm) as a daily series -> storm_total_labels.find_events (wet >= 1.0 mm, 1-3 days, dry ring);
snow truth = storm_total_labels.label over reports S-1..E+1 (trace = 0, any missing report drops the
station-event). Storms are clustered across stations by storm_total_models.storm_ids.
Model totals (clock-independent): hourly values summed from S-2 12Z to E+2 06Z, which covers report days
S-1..E+1 for both morning and midnight observers; snow = precipitation in hours with 2 m temperature
<= 0.5 C, at 10:1 (same derivation for all four models). A station-event is kept only if every model has
every hour at every lead (identical rows for all models). Native snowfall (cm -> in) is secondary, for
GEM, ICON and GFS from 2025-01, same rows.
Hits / misses: an observed storm (any station >= T) is a hit for a model-lead if the model total is >= T at
any of its kept station-events. False alarms: each model-lead's own storms (find_events on its own daily
precipitation, CST days, clustered), with model snow >= T at some station, that overlap no observed storm
reaching T (by date span) -> one false alarm each. CSI, frequency bias (hits + FA) / (hits + misses).
MAE: storm-weighted over station-events of observed >= 1" storms.
Intervals: season-block bootstrap of model-minus-model differences (2,000 draws, seed 16); if fewer than 3
seasons have observed storms, storm-level bootstrap instead, labelled. No ranking unless an interval clears
zero; fewer than 10 observed >= 1" storms -> "not enough storms".
"""
import datetime as dt
import gzip
import json
import os
from collections import defaultdict
from itertools import combinations
from pathlib import Path
import numpy as np
import storm_total_labels as L
import storm_total_models as M

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("Q16_DATA", ROOT / "q16-data"))
OUT = ROOT / "data/q16/score.json"
MODELS = {"GEM": "cmc_gem_gdps", "ICON": "icon_global", "GFS": "ncep_gfs_global", "ECMWF": "ecmwf_ifs025"}
LEADS = (1, 3, 5)
COLD_C = 0.5
START = dt.date(2024, 3, 1)
NATIVE_START = dt.date(2025, 1, 1)
THRESH = (1.0, 4.0)
BOOT, SEED = 2000, 16
CST = dt.timedelta(hours=6)


def season(d):
    return d.year if d.month >= 7 else d.year - 1


def load_obs():
    with gzip.open(DATA / "observations.json.gz", "rt") as f:
        raw = json.load(f)
    prcp, snow = defaultdict(dict), {}
    for st, date, el, val, mflag, qflag, _s, _t in raw["rows"]:
        v = int(val)
        if v < 0 or qflag.strip() or mflag.strip() in ("P", "A"):
            continue
        d = dt.datetime.strptime(date, "%Y%m%d").date()
        if el == "PRCP":
            prcp[st][d] = v / 10.0
        else:
            snow[(st, d.isoformat())] = ("trace", 0.0) if mflag.strip() == "T" else ("measured", v / 25.4)
    return prcp, snow


def load_forecasts():
    """{model: {station: {lead: {'t': [datetime], 'p': [...], 'T': [...], 's': [...]}}}}"""
    out = {}
    for name, mid in MODELS.items():
        per = defaultdict(lambda: {l: dict(t=[], p=[], T=[], s=[]) for l in LEADS})
        for path in sorted((DATA / "forecasts" / mid).glob("*.json.gz")):
            with gzip.open(path, "rt") as f:
                blk = json.load(f)
            for st, h in zip(blk["stations"], blk["hourly"]):
                times = [dt.datetime.fromisoformat(t) for t in h["time"]]
                for l in LEADS:
                    d = per[st][l]
                    d["t"] += times
                    d["p"] += h[f"precipitation_previous_day{l}"]
                    d["T"] += h[f"temperature_2m_previous_day{l}"]
                    d["s"] += h[f"snowfall_previous_day{l}"]
        out[name] = {st: {l: dict(v, idx={t: i for i, t in enumerate(v["t"])}) for l, v in leads.items()}
                     for st, leads in per.items()}
    return out


def window_hours(s, e):
    a = dt.datetime.combine(s - dt.timedelta(days=2), dt.time(12))
    b = dt.datetime.combine(e + dt.timedelta(days=2), dt.time(6))
    n = int((b - a).total_seconds() // 3600)
    return [a + dt.timedelta(hours=k + 1) for k in range(n)]  # hour-ending times


def model_total(series, hours, native=False):
    idx, snow, nat = series["idx"], 0.0, 0.0
    for t in hours:
        i = idx.get(t)
        if i is None:
            return None
        p, T, s = series["p"][i], series["T"][i], series["s"][i]
        if p is None or T is None:
            return None
        if T <= COLD_C:
            snow += p * 10 / 25.4
        if native:
            if s is None:
                return None
            nat += s / 2.54
    return (round(snow, 3), round(nat, 3)) if native else round(snow, 3)


def model_daily(series):
    """CST-day precipitation sums from hour-ending UTC values; only complete days."""
    days, count = defaultdict(float), defaultdict(int)
    for t, p in zip(series["t"], series["p"]):
        if p is None:
            continue
        d = (t - CST - dt.timedelta(minutes=1)).date()
        days[d] += p
        count[d] += 1
    return {d: v for d, v in days.items() if count[d] == 24}


def observed_rows(prcp, snow, fc):
    rows = []
    for st, P in prcp.items():
        for s, e, _ring in L.find_events(P):
            if s < START or L.season(s) != L.season(e):
                continue
            lab = L.label(snow, st, s, e)
            if lab is None:
                continue
            hours = window_hours(s, e)
            totals, native = {}, {}
            for name in MODELS:
                for l in LEADS:
                    ser = fc[name].get(st, {}).get(l)
                    use_native = name != "ECMWF" and s >= NATIVE_START
                    v = model_total(ser, hours, use_native) if ser else None
                    if v is None:
                        break
                    if use_native:
                        totals[(name, l)], native[(name, l)] = v
                    else:
                        totals[(name, l)] = v
                else:
                    continue
                break
            if len(totals) != len(MODELS) * len(LEADS):
                continue
            if s >= NATIVE_START and len(native) != 3 * len(LEADS):
                native = {}
            rows.append(dict(station=st, start=s, end=e, season=season(s), observed_in=lab[0],
                             model=totals, native=native))
    for r, k in zip(rows, M.storm_ids(rows)):
        r["storm"] = k
    return rows


def false_alarm_storms(fc, obs_spans, name, lead, T):
    events = []
    for st, leads in fc[name].items():
        ser = leads[lead]
        for s, e, _ in L.find_events(model_daily(ser)):
            if s < START:
                continue
            v = model_total(ser, window_hours(s, e))
            if v is not None and v >= T:
                events.append(dict(start=s, end=e, season=season(s)))
    spans = defaultdict(list)
    for ev, k in zip(events, M.storm_ids(events)):
        spans[k].append(ev)
    fa = []
    for evs in spans.values():
        a, b = min(x["start"] for x in evs), max(x["end"] for x in evs)
        if not any(a <= ob and oa <= b for oa, ob in obs_spans):
            fa.append(dict(start=a, end=b, season=evs[0]["season"]))
    return fa


def storms_of(rows):
    st = defaultdict(list)
    for r in rows:
        st[r["storm"]].append(r)
    return st


def contingency(storms, fas, key, T, field="model"):
    hit = miss = 0
    for rs in storms:
        if max(r["observed_in"] for r in rs) < T:
            continue
        if max(r[field][key] for r in rs) >= T:
            hit += 1
        else:
            miss += 1
    f = len(fas)
    return dict(hits=hit, misses=miss, false_alarms=f, csi=hit / (hit + miss + f) if hit + miss + f else None,
                frequency_bias=(hit + f) / (hit + miss) if hit + miss else None)


def mae(storms, key, field="model"):
    v = [np.mean([abs(r[field][key] - r["observed_in"]) for r in rs]) for rs in storms
         if max(r["observed_in"] for r in rs) >= 1.0]
    return float(np.mean(v)) if v else None


def main():
    if OUT.exists():
        raise SystemExit("Already scored once; the score is final.")
    prcp, snow = load_obs()
    fc = load_forecasts()
    rows = observed_rows(prcp, snow, fc)
    storms = storms_of(rows)
    obs_storms = list(storms.values())
    spans = {T: [(min(r["start"] for r in rs), max(r["end"] for r in rs)) for rs in obs_storms
                 if max(r["observed_in"] for r in rs) >= T] for T in THRESH}
    n1 = len(spans[1.0])
    keys = [(n, l) for n in MODELS for l in LEADS]
    fas = {(k, T): false_alarm_storms(fc, spans[T], k[0], k[1], T) for k in keys for T in THRESH}
    result = {}
    for n, l in keys:
        result[f"{n}_day{l}"] = dict(
            **{f"ge{int(T)}in": contingency(obs_storms, fas[((n, l), T)], (n, l), T) for T in THRESH},
            storm_weighted_mae_in=mae(obs_storms, (n, l)))
    # Native snowfall, secondary: GEM / ICON / GFS, storms from 2025-01 with native values on every row.
    nat_storms = [rs for rs in obs_storms if all(r["native"] for r in rs)]
    native = {f"{n}_day{l}": dict(ge1in_hits_misses=contingency(nat_storms, [], (n, l), 1.0, "native"),
                                  storm_weighted_mae_in=mae(nat_storms, (n, l), "native"))
              for n in ("GEM", "ICON", "GFS") for l in LEADS} if nat_storms else None
    # Intervals.
    seasons_with = sorted({rs[0]["season"] for rs in obs_storms if max(r["observed_in"] for r in rs) >= 1.0})
    block = len(seasons_with) >= 3
    rng = np.random.default_rng(SEED)
    units = defaultdict(list)
    for i, rs in enumerate(obs_storms):
        units[rs[0]["season"] if block else i].append(rs)
    fa_units = {k: defaultdict(list) for k in fas}
    for k, lst in fas.items():
        for x in lst:
            fa_units[k][x["season"] if block else None].append(x)
    ukeys = sorted(units)
    draws = defaultdict(lambda: defaultdict(list))
    for _ in range(BOOT):
        pick = rng.choice(len(ukeys), len(ukeys))
        sts = [rs for j in pick for rs in units[ukeys[j]]]
        for l in LEADS:
            vals = {}
            for n in MODELS:
                if block:
                    fa = [x for j in pick for x in fa_units[((n, l), 1.0)][ukeys[j]]]
                else:
                    fa = fas[((n, l), 1.0)]
                vals[n] = (contingency(sts, fa, (n, l), 1.0)["csi"], mae(sts, (n, l)))
            for a, b in combinations(MODELS, 2):
                if None not in (vals[a][0], vals[b][0]):
                    draws[l][f"{a}_minus_{b}_csi_ge1in"].append(vals[a][0] - vals[b][0])
                if None not in (vals[a][1], vals[b][1]):
                    draws[l][f"{a}_minus_{b}_mae_in"].append(vals[a][1] - vals[b][1])
    intervals = {f"day{l}": {k: dict(p05=round(float(np.percentile(v, 5)), 3), p95=round(float(np.percentile(v, 95)), 3),
                                     clears_zero=bool(np.percentile(v, 5) > 0 or np.percentile(v, 95) < 0), draws=len(v))
                             for k, v in d.items()} for l, d in draws.items()}
    report = dict(schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), design=__doc__,
                  station_events=len(rows), stations=len({r["station"] for r in rows}), storms=len(obs_storms),
                  observed_storms_ge1in=n1, observed_storms_ge4in=len(spans[4.0]),
                  enough_storms=n1 >= 10, bootstrap="season-block" if block else "storm-level (fewer than 3 seasons)",
                  seasons_with_ge1in_storms=seasons_with, results=result, native_snowfall_secondary=native,
                  intervals=intervals if n1 >= 10 else None,
                  note="Research only; nothing displayed. Rankings only where an interval clears zero.")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k not in ("design", "intervals")}, indent=1, default=str))


if __name__ == "__main__":
    main()
