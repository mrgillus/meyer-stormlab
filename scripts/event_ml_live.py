"""Live shadow run of the frozen event-watch ML models (WORKQUEUE Q13). Not displayed.

For each new 00Z operational GEFS cycle: extract the mode fields exactly as in the test archive
(gefs_mode_fields.extract), build the two day rows with the same feature code (event_ml_tables.day_rows),
check every frozen artifact's SHA-256, and archive per mode and lead day the model output, the frozen-cut-off
yes/no, the GEFS-member baseline call and whether the mode passed the hindcast gate. Then verify archived
calls whose valid day now has a fixed6_min5 label in data/asos_observed/live_daily.csv.gz.

Add-only: an init whose shard is complete is never refetched or rescored; an incomplete init is retried on
the next run and never scored. Output: data/event_ml/live/shards/<init>.json.gz, data/event_ml/live/<init>.json,
data/event_ml/live/verification.json, data/event_ml/live/latest.json.

Usage: python event_ml_live.py [YYYYMMDD ...]   (default: today's and yesterday's 00Z cycles, UTC)
Research data only; model output is model support, not a calibrated probability.
"""
from __future__ import annotations
import datetime as dt
import gzip
import hashlib
import json
import pickle
import sys
from pathlib import Path
import numpy as np
import event_baseline as B
import event_ml_fit as F
import event_ml_tables as T
import event_ml_test as X
import gefs_mode_fields as G

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "data/event_ml/live"


Q14 = ROOT / "data/event_ml/q14/frozen"


def load_shadow_extra():
    """Extra frozen models archived under their own key. Currently the Q14-label heavy-precip retest model
    (ML_ROADMAP "Heavy-precipitation retest on Q14 labels: result") as precipitation_q14; passed_gate comes from its
    own retest report. The page shows it in place of the original precipitation model (owner OK 2026-12-03)."""
    extra, hashes = {}, {}
    rep = Q14.parent / "test_report.json"
    q14_passed = set(json.loads(rep.read_text())["passed"]) if rep.exists() else set()
    if (Q14 / "manifest.json").exists():
        man = json.loads((Q14 / "manifest.json").read_text())
        for mode, info in man["models"].items():
            blob = (Q14 / f"{mode}.pkl").read_bytes()
            if hashlib.sha256(blob).hexdigest() != info["sha256"]:
                raise SystemExit(f"q14 {mode}: frozen artifact hash mismatch")
            extra[f"{mode}_q14"] = (mode, pickle.loads(blob), mode in q14_passed)
            hashes[f"{mode}_q14"] = info["sha256"]
    return extra, hashes


def passed_modes():
    return set(json.loads((ROOT / "data/event_ml/test_report.json").read_text())["passed"])


def run_init(init, man, models, passed, extra=None, extra_hashes=None):
    shard_path, out_path = LIVE / "shards" / f"{init}.json.gz", LIVE / f"{init}.json"
    if out_path.exists():
        return "kept"
    shard = G.extract("operational", init)
    if not shard["complete"]:
        print(init, "incomplete:", len(shard["errors"]), "errors (retry next run)", flush=True)
        return "incomplete"
    shard_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(shard_path, "wt") as f:
        json.dump(shard, f, separators=(",", ":"), allow_nan=False)
    days = []
    for r in T.day_rows(shard, {}):
        calls = {}
        for mode, fz in models.items():
            x = np.array([[r[c] for c in fz["features"]]], float)
            p = float(fz["model"].predict_proba(x)[0, 1])
            calls[mode] = dict(model_output=round(p, 4), ml_yes=p >= fz["cut_ml"],
                               members_yes=r[f"base_{mode}"] >= fz["k_members"], members=r[f"base_{mode}"],
                               passed_gate=mode in passed)
        for key, (mode, fz, q14_pass) in (extra or {}).items():
            x = np.array([[r[c] for c in fz["features"]]], float)
            p = float(fz["model"].predict_proba(x)[0, 1])
            calls[key] = dict(model_output=round(p, 4), ml_yes=p >= fz["cut_ml"],
                              members_yes=r[f"base_{mode}"] >= fz["k_members"], members=r[f"base_{mode}"],
                              passed_gate=q14_pass, label_mode=mode, gate="data/event_ml/q14/test_report.json")
        days.append(dict(valid=r["valid"], lead=r["lead"], calls=calls))
    out = dict(init=init, archive="operational", shard_fingerprint=G.FINGERPRINT,
               frozen_models={**{m: v["sha256"] for m, v in man["models"].items()}, **(extra_hashes or {})},
               note="Shadow run, not displayed. model_output is model support, not a calibrated probability.",
               days=days)
    out_path.write_text(json.dumps(out, indent=1) + "\n")
    print(init, "scored", flush=True)
    return "scored"


def verify():
    """Contingency counts of archived shadow calls against live fixed6_min5 labels."""
    B.OBS = B.OBS[1:]                                   # live ASOS only (the shadow starts Dec 2026)
    stations, need = B.LABEL_RULES["fixed6_min5"]
    obs = B.observed_region(stations, need)
    tallies = {}
    for p in sorted(LIVE.glob("2*.json")):
        for d in json.loads(p.read_text())["days"]:
            for mode, c in d["calls"].items():
                y = obs.get((c.get("label_mode", mode), d["valid"]))
                if y is None:
                    continue
                t = tallies.setdefault(mode, {k: dict(hits=0, misses=0, false_alarms=0, correct_negatives=0)
                                              for k in ("ml", "members")})
                for k in ("ml", "members"):
                    yes = c[f"{k}_yes"]
                    key = ("hits" if yes else "misses") if y else ("false_alarms" if yes else "correct_negatives")
                    t[k][key] += 1
    for t in tallies.values():
        for c in t.values():
            c["csi"] = F.csi_of(c)
    (LIVE / "verification.json").write_text(json.dumps(dict(
        note="Shadow verification, days 1-2, fixed6_min5 live labels. Small samples; not a gate.",
        modes=tallies), indent=1, default=float) + "\n")


def main(argv):
    today = dt.datetime.now(dt.timezone.utc).date()
    inits = argv or [(today - dt.timedelta(days=k)).strftime("%Y%m%d") for k in (1, 0)]
    man, models = X.load_frozen()
    passed = passed_modes()
    extra, extra_hashes = load_shadow_extra()
    for init in inits:
        try:
            run_init(init, man, models, passed, extra, extra_hashes)
        except Exception as e:                           # e.g. cycle not published yet
            print(init, "not available:", str(e)[:150], flush=True)
    write_latest()
    verify()


def write_latest():
    """data/event_ml/live/latest.json: the newest scored init, read by the page (passing modes only shown)."""
    scored = sorted(LIVE.glob("2*.json"))
    if scored:
        (LIVE / "latest.json").write_text(scored[-1].read_text())


if __name__ == "__main__":
    main(sys.argv[1:])
