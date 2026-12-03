"""Q15: score HRRR and RRFS against ASOS (ML_ROADMAP "Q15 short-range scoring design", committed before any day
was scored).

Day D (Central), region level, fixed6_min5 labels (historical + live ASOS files; the live file wins on overlap).
Forecasts: for each short-range model, the newest snapshot taken before 00:00 Central on D whose short_range
call for D is known (event_watch.forecast_series with the page's full-day rule: >= 23 hourly values).
Global n/4: event_watch.assess on the newest snapshot before 00:00 Central on D, only when all four models
have a call. Days without a label are skipped, never "no".

Outputs (data/short_range_score/): calls.csv.gz (every forecast-day call, labelled or not) and report.json.
report.json gives day and event counts per mode, and scores only for a mode that has >= 30 labelled days
with all calls and >= 10 observed event days (the design's look-once rule; record the look in ML_ROADMAP).
Usage: python short_range_score.py      Research data only; nothing is displayed.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import io
import json
from pathlib import Path
import numpy as np
import event_baseline as B
import event_watch as W

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/short_range_score"
SR = tuple(W.SHORT_MODELS)
MIN_DAYS, MIN_EVENTS, SEED, BLOCK = 30, 10, 20261203, 7


def snapshots():
    out = []
    for p in sorted(B.SNAPSHOTS.glob("*/*.json")):
        s = json.loads(p.read_text())
        if s.get("retrieved_at") and s.get("locations"):
            out.append((W.parse_time(s["retrieved_at"]), s, p.relative_to(ROOT).as_posix()))
    return sorted(out, key=lambda t: t[0])


def sr_status(snap, mode, day):
    if not snap.get("short_range"):
        return {}
    pts = W.forecast_series(snap, mode, day, day, models=W.SHORT_MODELS, source="short_range")["points"]
    return pts[0]["models"] if pts and pts[0]["time"] == day else {}


def calls(snaps):
    rows = []
    days = sorted({(t.astimezone(W.CT).date() + dt.timedelta(days=1)) for t, _, _ in snaps})
    for d in days:
        midnight = dt.datetime.combine(d, dt.time(0), W.CT)
        before = [x for x in snaps if x[0] < midnight][::-1]          # newest first
        if not before:
            continue
        ds = d.isoformat()
        for mode in B.MODES:
            row = dict(valid=ds, mode=mode)
            a = W.assess(before[0][1], mode, ds, ds)
            st = {m: (a["models"].get(m, "unknown") if a else "unknown") for m in B.MODELS}
            row["global_source"] = before[0][2]
            row["global_n"] = sum(v == "supports" for v in st.values()) if all(v != "unknown" for v in st.values()) else ""
            for m in SR:
                row[m], row[f"{m}_source"] = "", ""
                for _, s, src in before:
                    v = sr_status(s, mode, ds).get(m, "unknown")
                    if v != "unknown":
                        row[m], row[f"{m}_source"] = int(v == "supports"), src
                        break
            rows.append(row)
    return rows


def csi(f, o):
    h, fa, mi = int(np.sum(f & o)), int(np.sum(f & ~o)), int(np.sum(~f & o))
    return h / (h + fa + mi) if h + fa + mi else float("nan")


def block_interval(f1, f2, o, rng, n=2000):
    """Day-block bootstrap (7-day blocks) 90% interval of CSI(f1) - CSI(f2)."""
    idx = np.arange(len(o))
    blocks = [idx[i:i + BLOCK] for i in range(0, len(o), BLOCK)]
    diffs = []
    for _ in range(n):
        s = np.concatenate([blocks[j] for j in rng.integers(0, len(blocks), len(blocks))])
        diffs.append(csi(f1[s], o[s]) - csi(f2[s], o[s]))
    d = np.array(diffs)
    d = d[~np.isnan(d)]
    return [round(float(np.quantile(d, .05)), 4), round(float(np.quantile(d, .95)), 4)] if len(d) else None


def report(rows, obs):
    rng = np.random.default_rng(SEED)
    modes = {}
    for mode in B.MODES:
        r = [x for x in rows if x["mode"] == mode and (mode, x["valid"]) in obs
             and x["global_n"] != "" and all(x[m] != "" for m in SR)]
        r.sort(key=lambda x: x["valid"])
        o = np.array([obs[(mode, x["valid"])] for x in r], bool)
        rep = dict(days=len(r), event_days=int(o.sum()), ready=len(r) >= MIN_DAYS and o.sum() >= MIN_EVENTS)
        if rep["ready"]:
            g = np.array([x["global_n"] for x in r])
            srn = np.array([sum(x[m] for m in SR) for x in r])
            rep["csi"] = {m: round(csi(np.array([x[m] for x in r], bool), o), 4) for m in SR}
            rep["csi"].update({f"global>={k}": round(csi(g >= k, o), 4) for k in range(1, 5)})
            rep["csi"].update({f"global+sr>={k}": round(csi(g + srn >= k, o), 4) for k in range(1, 7)})
            kg = max(range(1, 5), key=lambda k: csi(g >= k, o))
            kc = max(range(1, 7), key=lambda k: csi(g + srn >= k, o))
            rep["best_global_k"], rep["best_combined_k"] = kg, kc
            rep["combined_minus_global_90"] = block_interval(g + srn >= kc, g >= kg, o, rng)
        modes[mode] = rep
    return modes


def main():
    rows = calls(snapshots())
    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["valid", "mode", "global_n", "global_source"] + [c for m in SR for c in (m, f"{m}_source")]
    with open(OUT / "calls.csv.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz, \
            io.TextIOWrapper(gz, newline="") as f:                 # mtime=0: unchanged calls give identical bytes
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    stations, need = B.LABEL_RULES["fixed6_min5"]
    obs = B.observed_region(stations, need)
    (OUT / "report.json").write_text(json.dumps(dict(
        design="ML_ROADMAP.md 'Q15 short-range scoring design'", label_rule="fixed6_min5",
        min_days=MIN_DAYS, min_event_days=MIN_EVENTS,
        note="Scores appear per mode only once ready; that is the single look. Research only, not displayed.",
        modes=report(rows, obs)), indent=1) + "\n")


if __name__ == "__main__":
    main()
