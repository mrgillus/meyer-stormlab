"""Heavy-precipitation retest on Q14-cleaned labels (ML_ROADMAP "Heavy-precipitation retest on Q14 labels: design").

Third look at the 2020-2025 test seasons; owner-approved 2026-12-03. Only the y_* label columns change: they are
rebuilt with event_ml_tables.labels_fixed6() from the Q14-rebuilt daily.csv.gz; every feature and baseline
column is copied verbatim from the original tables (checked). New files only; nothing existing is overwritten.

Steps: relabel reforecast -> refit 'precipitation' (same run_mode) -> freeze -> relabel operational -> test.
Usage: python event_ml_q14_precip.py
Research data only.
"""
from __future__ import annotations
import csv
import gzip
import hashlib
import json
import math
import pickle
import subprocess
from pathlib import Path
import pandas as pd
import event_ml_fit as F
import event_ml_tables as T
import event_ml_test as X

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "data/event_ml/tables"
OUT = ROOT / "data/event_ml/q14"
MODE = "precipitation"


def relabel(name, labels):
    src, dst = TABLES / f"{name}.csv.gz", TABLES / f"{name}_q14.csv.gz"
    if dst.exists():
        raise SystemExit(f"{dst} exists; add-only")
    with gzip.open(src, "rt", newline="") as f:
        rows = list(csv.DictReader(f))
    cols = list(rows[0])
    changed = {m: dict(yes_to_no=0, no_to_yes=0, to_missing=0, from_missing=0) for m in T.MODES}
    for r in rows:
        for m in T.MODES:
            y = labels.get((m, r["valid"]))
            new = "" if y is None else str(int(y))
            old = r[f"y_{m}"]
            if old != new:
                key = ("to_missing" if new == "" else "from_missing" if old == "" else
                       "yes_to_no" if old == "1" else "no_to_yes")
                changed[m][key] += 1
            r[f"y_{m}"] = new
    with gzip.open(dst, "wt", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    a, b = pd.read_csv(src), pd.read_csv(dst)
    keep = [c for c in cols if not c.startswith("y_")]
    if not a[keep].equals(b[keep]):
        raise SystemExit(f"{name}: feature columns differ after relabel")
    return dst, changed


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    OUT.joinpath("frozen").mkdir(parents=True, exist_ok=True)
    if (OUT / "frozen" / f"{MODE}.pkl").exists():
        raise SystemExit("already frozen; add-only")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    labels = T.labels_fixed6()
    ref, ref_changes = relabel("reforecast", labels)
    df = pd.read_csv(ref)
    feats = F.features(df)
    assert feats == json.loads((ROOT / "data/event_ml/frozen/manifest.json").read_text())["features"]
    rep, frozen = F.run_mode(df, MODE, feats)
    blob = pickle.dumps(frozen, protocol=5)
    (OUT / "frozen" / f"{MODE}.pkl").write_bytes(blob)
    man = dict(frozen_from_commit=commit, table=str(ref.relative_to(ROOT)), table_sha256=sha(ref), features=feats,
               clf=F.CLF, sklearn=__import__("sklearn").__version__,
               models={MODE: dict(sha256=hashlib.sha256(blob).hexdigest(), cut_ml=frozen["cut_ml"],
                                  cut_climatology=frozen["cut_climatology"], k_members=frozen["k_members"])},
               note="Frozen before the Q14 operational table is built.")
    (OUT / "frozen" / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    (OUT / "dev_report.json").write_text(json.dumps(dict(
        design="ML_ROADMAP.md 'Heavy-precipitation retest on Q14 labels: design'", code_commit=commit,
        table=man["table"], table_sha256=man["table_sha256"], label_changes=ref_changes, modes={MODE: rep}),
        indent=1, default=float) + "\n")
    a = rep["lead_all"]
    print("dev", MODE, "csi ml/clim/members", a["ml"]["csi"], a["climatology"]["csi"], a["members"]["csi"], flush=True)
    # test: only after freezing
    loaded = pickle.loads((OUT / "frozen" / f"{MODE}.pkl").read_bytes())
    assert hashlib.sha256((OUT / "frozen" / f"{MODE}.pkl").read_bytes()).hexdigest() == man["models"][MODE]["sha256"]
    op, op_changes = relabel("operational", labels)
    t = X.evaluate(pd.read_csv(op), MODE, loaded, rep["events"])
    (OUT / "test_report.json").write_text(json.dumps(dict(
        gate="ML_ROADMAP.md 'Owner decision: historical hindcast gate' (third look at the test seasons)",
        code_commit=commit, table=str(op.relative_to(ROOT)), table_sha256=sha(op),
        frozen_manifest_sha256=sha(OUT / "frozen" / "manifest.json"), label_changes=op_changes,
        modes={MODE: t}, passed=[MODE] if t["pass"] else []), indent=1, default=float) + "\n")
    a = t["lead_all"]
    print("test", MODE, "PASS" if t["pass"] else "fail", "csi ml/clim/members", a["ml"]["csi"],
          a["climatology"]["csi"], a["members"]["csi"], "event days", t["event_days"], t["checks"], flush=True)


if __name__ == "__main__":
    main()
