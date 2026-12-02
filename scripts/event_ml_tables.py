"""Step-4 tables for the event-watch ML (ML_ROADMAP "Step 4 design", fixed before any table or fit).

One row per (init, lead day) from the GEFS mode-field shards (scripts/gefs_mode_fields.py, data branch
archive/gefs-mode-fields), with:
  * features: identical code for the reforecast (development) and operational (test) archives;
  * base_*: GEFS-member baseline counts ("members crossing the threshold"), never used as features;
  * y_*: fixed6_min5 labels from data/asos_observed/daily.csv.gz (NaN where the day has no label).

Only shards that are complete with the current fingerprint are used; incomplete inits are excluded whole
and listed in the manifest. Missing values stay NaN; nothing is filled.

Interpretations written down with the code (the design is silent on them):
  * "regional" = max (or min) over the six station points; ensemble mean = mean over members of that.
  * Proxy conditions "at the same time" are also at the same point; the precipitation part of a proxy is the
    member's day total, max over points.
  * Dew point uses MSLP as the pressure (no surface pressure was extracted); recorded as a limitation.

Usage: python event_ml_tables.py <archive> <shard dir> <out csv.gz>
The operational table must not be built before the development models are frozen (hindcast gate).
Research data only.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import sys
from pathlib import Path
import event_baseline as B
import gefs_mode_fields as G

ROOT = Path(__file__).resolve().parents[1]
MODES = B.MODES                                 # 8 ASOS modes + freeze, cold, heat
DAYS = {1: ((12, 18, 24, 30), (18, 30)), 2: ((36, 42, 48, 54), (42, 54))}   # window ends, two times
NAN = float("nan")
MM_IN = 25.4
MS_MPH = 2.23694


def f_of(k):
    return (k - 273.15) * 9 / 5 + 32


def nanmean(v):
    v = [x for x in v if not math.isnan(x)]
    return sum(v) / len(v) if v else NAN


def dewpoint_c(q, t_k, p_pa):
    e = q * (p_pa / 100) / (0.622 + 0.378 * q)                 # vapour pressure, hPa
    if e <= 0:
        return NAN
    g = math.log(e / 6.112)
    return 243.5 * g / (17.67 - g)


def grid(shard):
    """{(field, member, hour): [values at the six points]}"""
    return {(r["field"], r["member"], r["hour"]): r["values"] for r in shard["rows"]}


def day_rows(shard, labels):
    g = grid(shard)
    init = dt.date(int(shard["init"][:4]), int(shard["init"][4:6]), int(shard["init"][6:]))
    npts = len(shard["points"])
    out, totals = [], {}
    for lead, (ends, times) in DAYS.items():
        # 00Z init on date D: hours 06-30 are 06Z D .. 06Z D+1 = Central day D (the design's own day definition).
        # Fixed 2026-12-02: the first build used D + lead, one day late (ML_ROADMAP "Valid-day bug").
        valid = init + dt.timedelta(days=lead - 1)
        r = {"init": shard["init"], "archive": shard["archive"], "valid": valid.isoformat(), "lead": lead,
             "season": valid.year if valid.month >= 9 else valid.year - 1}
        doy = valid.timetuple().tm_yday
        r["doy_sin"], r["doy_cos"] = math.sin(2 * math.pi * doy / 365.25), math.cos(2 * math.pi * doy / 365.25)
        # precipitation: member day totals (in) per point
        tot = {m: [sum(g[("apcp", m, h)][i] for h in ends) / MM_IN for i in range(npts)] for m in G.CORE_MEMBERS}
        mx = [max(v) for v in tot.values()]
        totals[lead] = sum(mx) / len(mx)
        r["apcp_mean_maxpt"], r["apcp_maxmem"], r["apcp_minmem"] = totals[lead], max(mx), min(mx)
        for thr, name in ((0.01, "001"), (0.25, "025"), (1.25, "125")):
            r[f"apcp_n{name}"] = sum(v >= thr for v in mx)
        r["apcp_prevday"] = totals.get(lead - 1, NAN)
        # max / min temperature: member day extremes, regional
        tx = [f_of(max(max(g[("tmax", m, h)]) for h in ends)) for m in G.CORE_MEMBERS]
        tn = [f_of(min(min(g[("tmin", m, h)]) for h in ends)) for m in G.CORE_MEMBERS]
        r["tmax_mean"], r["tmax_spread"], r["tmax_maxmem"] = sum(tx) / len(tx), max(tx) - min(tx), max(tx)
        r["tmin_mean"], r["tmin_spread"], r["tmin_minmem"] = sum(tn) / len(tn), max(tn) - min(tn), min(tn)
        r["tmax_n100"] = sum(v >= 100 for v in tx)
        r["tmin_n32"], r["tmin_n10"] = sum(v <= 32 for v in tn), sum(v <= 10 for v in tn)
        # two-member fields at the day's two times
        per = {}                                                # (member, time) -> derived point lists
        for m in G.OTHER_MEMBERS:
            for t in times:
                v = {f: g[(f, m, t)] for f in G.FIELDS if f not in G.CORE}
                d = dict(v)
                d["wspd10"] = [math.hypot(a, b) for a, b in zip(v["u10"], v["v10"])]
                d["wspd850"] = [math.hypot(a, b) for a, b in zip(v["u850"], v["v850"])]
                d["shear"] = [math.hypot(a - c, b - e) for a, b, c, e in zip(v["u500"], v["v500"], v["u10"], v["v10"])]
                d["dpd"] = [tk - 273.15 - dewpoint_c(q, tk, p) for q, tk, p in zip(v["spfh2"], v["t2m"], v["mslp"])]
                per[(m, t)] = d
        for k, t in enumerate(times, 1):
            mem = [per[(m, t)] for m in G.OTHER_MEMBERS]
            for f in ("cape", "gust", "hlcy", "pwat", "tcdc", "hpbl", "t2m", "t925", "t850", "spfh2",
                      "wspd10", "wspd850", "shear"):
                r[f"{f}_max_t{k}"] = nanmean([max(d[f]) for d in mem])
            for f in ("cin", "mslp", "hpbl", "wspd10", "dpd"):
                r[f"{f}_min_t{k}"] = nanmean([min(d[f]) for d in mem])
            r[f"mslp_range_t{k}"] = nanmean([max(d["mslp"]) - min(d["mslp"]) for d in mem])
        r["gust_maxmem"] = max(max(per[k]["gust"]) for k in per) * MS_MPH
        r["cape_maxmem"] = max(max(per[k]["cape"]) for k in per)
        # GEFS-member baseline counts (ML_ROADMAP step-4 "Baselines"); not features
        r["base_rain"] = sum(v >= 0.25 for v in mx)
        r["base_precipitation"] = sum(v >= 1.25 for v in mx)
        r["base_freeze"], r["base_cold"], r["base_heat"] = r["tmin_n32"], r["tmin_n10"], r["tmax_n100"]
        two = {m: max(tot[m]) for m in G.OTHER_MEMBERS}          # c00 / p01 day total, max over points

        def count(cond):
            return sum(any(cond(per[(m, t)], i, two[m]) for t in times for i in range(npts)) for m in G.OTHER_MEMBERS)

        r["base_wind"] = count(lambda d, i, p: d["gust"][i] * MS_MPH >= 45)
        r["base_thunderstorm"] = count(lambda d, i, p: d["cape"][i] >= 500 and p >= 0.04)
        r["base_fog"] = count(lambda d, i, p: d["dpd"][i] <= 1 and d["wspd10"][i] <= 3)
        r["base_drizzle"] = sum(0.01 <= two[m] <= 0.10 and all(min(per[(m, t)]["tcdc"]) >= 90 for t in times)
                                for m in G.OTHER_MEMBERS)
        r["base_ice"] = count(lambda d, i, p: p >= 0.01 and d["t2m"][i] <= 273.15 and d["t850"][i] > 273.15)
        r["base_light_snow"] = count(lambda d, i, p: p >= 0.01 and d["t2m"][i] <= 275.15
                                     and d["t925"][i] <= 273.15 and d["t850"][i] <= 273.15)
        for mode in MODES:
            y = labels.get((mode, r["valid"]))
            r[f"y_{mode}"] = NAN if y is None else int(y)
        out.append(r)
    return out


def labels_fixed6():
    B.OBS = B.OBS[:1]                       # historical ISD file only; live data starts Nov 2026
    stations, need = B.LABEL_RULES["fixed6_min5"]
    return B.observed_region(stations, need)


def build(archive, shard_dir, out_path):
    labels = labels_fixed6()
    rows, excluded, used = [], [], []
    for p in sorted(Path(shard_dir).glob(f"{archive}/*/*.json.gz")):
        s = json.loads(gzip.open(p, "rt").read())
        if not (s.get("complete") and s.get("fingerprint") == G.FINGERPRINT and s.get("archive") == archive):
            excluded.append(p.name[:8])
            continue
        used.append(hashlib.sha256(p.read_bytes()).hexdigest())
        rows += day_rows(s, labels)
    cols = list(rows[0])
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wt", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if isinstance(v, float) and math.isnan(v) else
                            round(v, 5) if isinstance(v, float) else v) for k, v in r.items()})
    manifest = dict(archive=archive, rows=len(rows), inits_used=len(used), inits_excluded=excluded,
                    shard_fingerprint=G.FINGERPRINT,
                    shards_sha256=hashlib.sha256("".join(used).encode()).hexdigest(),
                    labels={m: dict(events=sum(r[f"y_{m}"] == 1 for r in rows),
                                    labelled=sum(not math.isnan(r[f"y_{m}"]) for r in rows)) for m in MODES},
                    columns=cols)
    Path(str(out_path).replace(".csv.gz", ".manifest.json")).write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


if __name__ == "__main__":
    m = build(sys.argv[1], sys.argv[2], sys.argv[3])
    print(json.dumps({k: v for k, v in m.items() if k != "columns"}, indent=1))
