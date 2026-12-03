"""Q8: do single GEFS members signal the heavy-snow precipitation-miss storms? (ML_ROADMAP "Q8 design",
committed before any member-level look). Descriptive only: no fitting, fixed thresholds 3" and 4".

Rows and storm ids: data/storm_total_ring/predictions.csv.gz (combined scope, init S). Member cold liquid is
recomputed from the same station archives with exactly the storm_total_models.features() cold rule
(pr * cold summed over the storm's days, per member); its member mean must reproduce cold_precip_mm (checked).
Signals per storm, over all of its stations: ensemble mean = max physical_10to1; member = max over stations
and the five members of cold liquid x 10. Writes data/storm_member_signal/report.json.
Needs the archive/gefs-stations-wide data branch at $WIDE_DATA (pinned commit recorded). Research only.
"""
from __future__ import annotations
import datetime as dt
import json
import subprocess
from pathlib import Path
import numpy as np
import pandas as pd
import storm_total_models as M
import storm_total_ring as R

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/storm_total_ring/predictions.csv.gz"
OUT = ROOT / "data/storm_member_signal"
THRESHOLDS = (3.0, 4.0)
HEAVY = 4.0


def member_cold_mm(arch, i, start, days):
    init = arch.get(start, {})
    leads = [24 * (k + 1) for k in range(days)]
    if not all(l in init for l in leads):
        return None
    t2m = np.array([init[l][0, :, i] for l in leads])
    t850 = np.array([init[l][1, :, i] for l in leads])
    pr = np.maximum(np.array([init[l][2, :, i] for l in leads]), 0)
    cold = (t2m <= M.COLD_T2M) & (t850 <= M.COLD_T850)
    return (pr * cold).sum(0)                                   # per member, mm


def member_rows():
    out = {}
    for name, stations, arch, prof, members, obs, prov in R.sources():
        rows, _ = R.station_labels(name, stations, arch, obs)
        for r in rows:
            v = member_cold_mm(arch, r["point_index"], r["start"], r["days"])
            if v is not None:
                out[(name, r["station"], r["start"].isoformat())] = v
    return out


def scores(flag, heavy):
    h, fa, mi = int((flag & heavy).sum()), int((flag & ~heavy).sum()), int((~flag & heavy).sum())
    return dict(hits=h, false_alarms=fa, misses=mi, csi=round(h / (h + fa + mi), 3) if h + fa + mi else None)


def main():
    d = pd.read_csv(SRC)
    mem = member_rows()
    keys = list(zip(d.source, d.station, d.start))
    missing = [k for k in keys if k not in mem]
    d = d[[k in mem for k in keys]].copy()
    vals = [mem[k] for k in zip(d.source, d.station, d.start)]
    d["member_mean_mm"] = [float(v.mean()) for v in vals]
    d["member_max10"] = [float(v.max()) * 10 / 25.4 for v in vals]
    err = float(np.abs(d.member_mean_mm - d.cold_precip_mm).max())
    assert err < 1e-3, f"member mean does not reproduce cold_precip_mm (max diff {err})"
    g = d.groupby("storm").agg(obs=("observed_in", "max"), mean10=("physical_10to1", "max"),
                               member10=("member_max10", "max"), pwat=("pwat_max_mm", "max"),
                               q700=("q700_max_gkg", "max"), w700=("w700_min", "min"))
    heavy = (g.obs >= HEAVY).to_numpy()
    # The miss set is defined as in "Where heavy storms are lost" (storm_total_miss_diagnostic.py): mean liquid x 10
    # at the storm's >= 4" stations only. A first run used all stations here (12 storms); corrected 2026-12-03 to
    # match the design, both reported.
    hv = d[d.observed_in >= HEAVY].groupby("storm")["physical_10to1"].max().reindex(g.index)
    miss22 = heavy & (hv < 3).fillna(False).to_numpy()
    miss_all_stations = heavy & (g.mean10 < 3).to_numpy()
    rep = dict(design="ML_ROADMAP.md 'Q8 design'", source=str(SRC.relative_to(ROOT)),
               wide_data_commit=subprocess.run(["git", "-C", str(R.WIDE_DATA), "rev-parse", "HEAD"],
                                               capture_output=True, text=True).stdout.strip(),
               rows=len(d), rows_without_member_data=len(missing), storms=len(g), heavy_storms=int(heavy.sum()),
               precip_miss_storms=int(miss22.sum()), precip_miss_storms_all_station_mean=int(miss_all_stations.sum()),
               member_mean_check_max_abs_diff_mm=err, signals={})
    for name, col in (("ensemble_mean", "mean10"), ("max_member", "member10")):
        for t in THRESHOLDS:
            flag = (g[col] >= t).to_numpy()
            rep["signals"][f"{name}>={t:g}in"] = dict(
                precip_miss_storms_flagged=int((flag & miss22).sum()),
                all_station_miss_storms_flagged=int((flag & miss_all_stations).sum()), heavy_storms_flagged=int((flag & heavy).sum()),
                non_heavy_storms_flagged=int((flag & ~heavy).sum()), **scores(flag, heavy))
    groups = {"precip_miss": miss22, "other_heavy": heavy & ~miss22, "non_heavy": ~heavy}
    rep["context_medians"] = {k: {c: round(float(g.loc[m, c].median()), 3) for c in ("member10", "pwat", "q700", "w700")}
                              for k, m in groups.items()}
    rep["precip_miss_storm_detail"] = [dict(storm=int(s), max_observed_in=round(float(r.obs), 1),
                                            mean_liq10=round(float(r.mean10), 2), max_member_liq10=round(float(r.member10), 2))
                                       for s, r in g[miss22].sort_values("member10").iterrows()]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps({k: rep[k] for k in ("rows", "rows_without_member_data", "storms", "heavy_storms",
                                          "precip_miss_storms", "signals", "context_medians")}, indent=1))


if __name__ == "__main__":
    main()
