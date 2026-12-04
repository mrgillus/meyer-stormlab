"""Q7 development-only frozen heads; see docs/dual-snowfall-freeze.md."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
import storm_total_transfer as T

def digest(data):
    return hashlib.sha256(data).hexdigest()

def arrays(rows):
    if not rows or any(not 1999 <= int(r["season"]) <= 2019 for r in rows):
        raise ValueError("Development seasons only")
    X = np.asarray([[r[k] for k in T.FEATS] for r in rows], dtype=float)
    y = np.asarray([r["observed_in"] for r in rows], dtype=float)
    if not np.isfinite(X).all() or not np.isfinite(y).all() or (y < 0).any():
        raise ValueError("Invalid training data")
    inside = X[:, T.FEATS.index("cold_precip_mm")] >= T.H.REGIME_MM
    if not inside.any():
        raise ValueError("No in-regime training rows")
    return X, y, inside

def fit(rows):
    X, y, inside = arrays(rows)
    models = {}
    for name, weights in (("amount", np.ones(len(y))), ("heavy", 1+y)):
        for suffix, mask in (("general", np.ones(len(y), dtype=bool)), ("regime", inside)):
            models[name+"_"+suffix] = HistGradientBoostingRegressor(**T.M.TREE).fit(
                X[mask], y[mask], sample_weight=weights[mask])
    return models

def predict(models, features):
    x = np.asarray([[features[k] for k in T.FEATS]], dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("Missing or nonfinite inference features")
    suffix = "regime" if features["cold_precip_mm"] >= T.H.REGIME_MM else "general"
    return T.D.dual_output(*(float(max(0, models[k+"_"+suffix].predict(x)[0]))
                             for k in ("amount", "heavy")))

def freeze(rows, provenance, out, revisions):
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    X, y, _ = arrays(rows)
    fingerprint = digest(json.dumps([dict(season=r["season"], station=r.get("station"),
        start=str(r.get("start")), source=r.get("source"),
        features=list(x), observed=float(t)) for r,x,t in zip(rows,X,y)],
        sort_keys=True, allow_nan=False, default=str).encode())
    models = fit(rows)
    out.mkdir(parents=True, exist_ok=False)
    artifact = out / "heads.joblib"
    joblib.dump(models, artifact)
    manifest = dict(schema=1, research_only=True, rows=len(rows), features=T.FEATS,
        seasons=sorted({int(r["season"]) for r in rows}), training_sha256=fingerprint,
        archive_provenance=provenance, revisions=revisions, artifact_sha256=digest(artifact.read_bytes()),
        tree=T.M.TREE, regime_mm=T.H.REGIME_MM, versions=dict(numpy=np.__version__,
        sklearn=sklearn.__version__, joblib=joblib.__version__),
        feature_ranges={k:[float(a),float(b)] for k,a,b in zip(T.FEATS,X.min(axis=0),X.max(axis=0))})
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2,allow_nan=False,default=str)+"\n")
    return manifest

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    a=p.parse_args()
    if Path(a.out).exists():
        raise FileExistsError(a.out)
    revisions={k:subprocess.check_output(["git","-C",str(v),"rev-parse","HEAD"],text=True).strip()
               for k,v in (("source",T.R.ROOT),("wide",T.R.WIDE_DATA))}
    _, rows, _, _, provenance=T.R.build()
    print(json.dumps(freeze(rows, provenance, a.out, revisions),indent=2,default=str))

if __name__=="__main__":
    main()
