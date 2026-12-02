"""One-time untouched test of the frozen event-watch ML models (ML_ROADMAP "Owner decision: historical hindcast
gate" and "Step 4 design"). Committed before the operational table is built.

Reads data/event_ml/frozen/*.pkl (each SHA-256 checked against the frozen manifest) and the operational table
(operational GEFS inits 2020-10-01 .. 2025-08-24). Nothing is refit or re-tuned: frozen model, frozen ML cut-off,
frozen climatology (development event rates, +-15 days) with its frozen cut-off, frozen member k.

Pass, per mode (both lead days pooled): at least 10 observed event days in the test seasons (and the
development seasons); ML CSI >= climatology CSI and >= GEFS-member CSI; and for each baseline the season-block
bootstrap 90% interval of ML minus baseline CSI not entirely below zero. A failing mode stays off the page.
Probabilities are never displayed; reliability is reported.

Usage: python event_ml_test.py [operational table] [out json]
Research data only.
"""
from __future__ import annotations
import hashlib
import json
import pickle
import subprocess
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import event_ml_fit as F

ROOT = Path(__file__).resolve().parents[1]
TABLE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data/event_ml/tables/operational.csv.gz"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data/event_ml/test_report.json"
FROZEN = ROOT / "data/event_ml/frozen"


def load_frozen():
    man = json.loads((FROZEN / "manifest.json").read_text())
    models = {}
    for mode, info in man["models"].items():
        blob = (FROZEN / f"{mode}.pkl").read_bytes()
        if hashlib.sha256(blob).hexdigest() != info["sha256"]:
            raise SystemExit(f"{mode}: frozen artifact hash mismatch")
        models[mode] = pickle.loads(blob)
    return man, models


def evaluate(df, mode, fz, dev_events):
    d = df[df[f"y_{mode}"].notna()].reset_index(drop=True)
    y = d[f"y_{mode}"].to_numpy(int)
    p = fz["model"].predict_proba(d[fz["features"]].to_numpy(float))[:, 1]
    doy = pd.to_datetime(d["valid"]).dt.dayofyear.to_numpy()
    pc = F.clim_prob(np.array(fz["climatology"]["doy"]), np.array(fz["climatology"]["y"]), doy)
    yes = dict(ml=p >= fz["cut_ml"], climatology=pc >= fz["cut_climatology"],
               members=d[f"base_{mode}"].to_numpy() >= fz["k_members"])
    seasons = d["season"].to_numpy()
    rng = np.random.default_rng(F.SEED)
    rep = dict(events=int(y.sum()), event_days=int(d.loc[y == 1, "valid"].nunique()), rows=len(y),
               seasons=sorted(int(s) for s in np.unique(seasons)))
    for lead in ("all", 1, 2):
        sel = np.ones(len(y), bool) if lead == "all" else d["lead"].to_numpy() == lead
        r = {k: F.scores(y[sel], v[sel]) for k, v in yes.items()}
        bs_ml, bs_cl = np.mean((p[sel] - y[sel]) ** 2), np.mean((pc[sel] - y[sel]) ** 2)
        r["brier_skill_vs_climatology"] = round(float(1 - bs_ml / bs_cl), 4) if bs_cl else None
        r["ml_minus_climatology_csi_90"] = F.bootstrap(y[sel], yes["ml"][sel], yes["climatology"][sel], seasons[sel], rng)
        r["ml_minus_members_csi_90"] = F.bootstrap(y[sel], yes["ml"][sel], yes["members"][sel], seasons[sel], rng)
        if lead == "all":
            r["reliability"] = F.reliability(y, p)
        rep[f"lead_{lead}"] = r
    a = rep["lead_all"]
    checks = dict(
        enough_events=rep["event_days"] >= F.MIN_EVENTS and dev_events >= F.MIN_EVENTS,
        csi_vs_climatology=a["ml"]["csi"] >= a["climatology"]["csi"],
        csi_vs_members=a["ml"]["csi"] >= a["members"]["csi"],
        interval_vs_climatology=a["ml_minus_climatology_csi_90"][1] >= 0,
        interval_vs_members=a["ml_minus_members_csi_90"][1] >= 0)
    rep["checks"], rep["pass"] = checks, all(checks.values())
    return rep


def main():
    man, models = load_frozen()
    df = pd.read_csv(TABLE)
    assert set(df["archive"]) == {"operational"}, "the test reads the operational table only"
    dev = json.loads((ROOT / "data/event_ml/dev_report.json").read_text())
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    report = dict(gate="ML_ROADMAP.md 'Owner decision: historical hindcast gate'", code_commit=commit,
                  table=str(TABLE.relative_to(ROOT)), table_sha256=hashlib.sha256(TABLE.read_bytes()).hexdigest(),
                  frozen_manifest_sha256=hashlib.sha256((FROZEN / "manifest.json").read_bytes()).hexdigest(),
                  modes={})
    for mode, fz in models.items():
        rep = evaluate(df, mode, fz, dev["modes"][mode]["events"])
        report["modes"][mode] = rep
        a = rep["lead_all"]
        print(mode, "PASS" if rep["pass"] else "fail", "csi ml/clim/members", round(a["ml"]["csi"], 3),
              round(a["climatology"]["csi"], 3), round(a["members"]["csi"], 3), "event days", rep["event_days"],
              flush=True)
    report["passed"] = [m for m, r in report["modes"].items() if r["pass"]]
    OUT.write_text(json.dumps(report, indent=1, default=float) + "\n")


if __name__ == "__main__":
    main()
