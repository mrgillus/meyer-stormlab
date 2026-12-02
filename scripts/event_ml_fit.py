"""Step-4 development fit and freeze for the event-watch ML (ML_ROADMAP "Step 4 design").

Development only: reads data/event_ml/tables/reforecast.csv.gz (GEFSv12 reforecast inits 2006-2019). Never
reads the operational test table. For each mode:
  * outer leave-one-season-out over the development seasons;
  * inside each outer fold, the yes/no cut-off (and the baselines' cut-off / k) is chosen to maximize CSI on
    inner leave-one-season-out predictions over that fold's training seasons only;
  * baselines on the same rows and folds: climatology (+-15-day event rate of the training seasons) and
    "at least k GEFS members cross the threshold" (base_* columns);
  * scores: contingency counts, CSI/POD/FAR/bias, Brier skill vs climatology, reliability, season-block
    bootstrap 90% intervals of ML minus baseline CSI (2,000 resamples, seed 0).
Freeze: one model per mode refit on all development rows, cut-off chosen on the outer leave-one-season-out
predictions, climatology table and k from all development seasons. Pickles and their SHA-256 go to
data/event_ml/frozen/; nothing here is displayed.

Usage: python event_ml_fit.py [table] [out dir]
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
from joblib import Parallel, delayed
from sklearn.ensemble import HistGradientBoostingClassifier
import event_ml_tables as T

ROOT = Path(__file__).resolve().parents[1]
TABLE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data/event_ml/tables/reforecast.csv.gz"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data/event_ml"
CLF = dict(max_iter=200, learning_rate=0.05, max_depth=3, min_samples_leaf=20, l2_regularization=1.0,
           random_state=0)                                      # storm_total_heavy.CLF (heavy-snow settings)
GRID = np.round(np.arange(0.02, 0.981, 0.01), 2)
META = {"init", "archive", "valid", "season"}
CORE_MODES = {"rain", "precipitation", "freeze", "cold", "heat"}  # 5-member baselines; the rest use 2
MIN_EVENTS = 10
BOOT, SEED = 2000, 0


def features(df):
    return [c for c in df.columns if c not in META and not c.startswith(("base_", "y_"))]


def counts(y, yes):
    y, yes = np.asarray(y, bool), np.asarray(yes, bool)
    return dict(hits=int((y & yes).sum()), misses=int((y & ~yes).sum()),
                false_alarms=int((~y & yes).sum()), correct_negatives=int((~y & ~yes).sum()))


def csi_of(c):
    d = c["hits"] + c["misses"] + c["false_alarms"]
    return c["hits"] / d if d else float("nan")


def scores(y, yes):
    c = counts(y, yes)
    h, m, f = c["hits"], c["misses"], c["false_alarms"]
    c.update(csi=csi_of(c), pod=h / (h + m) if h + m else None, far=f / (h + f) if h + f else None,
             bias=(h + f) / (h + m) if h + m else None, events=h + m, n=len(y))
    return c


def best_cut(y, p, grid=GRID):
    """Cut-off maximizing CSI (ties -> the lowest cut-off)."""
    y = np.asarray(y, bool)
    best, bc = -1.0, grid[0]
    for g in grid:
        v = csi_of(counts(y, p >= g))
        if v == v and v > best + 1e-12:
            best, bc = v, g
    return float(bc)


def clim_prob(train_doy, train_y, doy):
    """Event rate of the training rows within +-15 days of each target day-of-year (circular)."""
    train_doy, train_y = np.asarray(train_doy), np.asarray(train_y, float)
    out = np.empty(len(doy))
    for d in np.unique(doy):
        dist = np.abs(train_doy - d)
        sel = np.minimum(dist, 366 - dist) <= 15
        out[np.asarray(doy) == d] = train_y[sel].mean() if sel.any() else train_y.mean()
    return out


def fit_predict(Xtr, ytr, Xte):
    return HistGradientBoostingClassifier(**CLF).fit(Xtr, ytr).predict_proba(Xte)[:, 1]


def inner_oof(X, y, doy, seasons):
    """Inner leave-one-season-out ML and climatology probabilities over the given rows."""
    p_ml, p_cl = np.empty(len(y)), np.empty(len(y))
    for s in np.unique(seasons):
        te, tr = seasons == s, seasons != s
        p_ml[te] = fit_predict(X[tr], y[tr], X[te])
        p_cl[te] = clim_prob(doy[tr], y[tr], doy[te])
    return p_ml, p_cl


def best_k(y, n, kmax):
    y = np.asarray(y, bool)
    vals = [(csi_of(counts(y, n >= k)), -k) for k in range(1, kmax + 1)]
    v, negk = max((v if v == v else -1, nk) for v, nk in vals)
    return -negk


def outer_fold(X, y, doy, base, seasons, s, kmax):
    te, tr = seasons == s, seasons != s
    pi_ml, pi_cl = inner_oof(X[tr], y[tr], doy[tr], seasons[tr])
    cut_ml, cut_cl = best_cut(y[tr], pi_ml), best_cut(y[tr], pi_cl)
    k = best_k(y[tr], base[tr], kmax)
    return dict(season=int(s), idx=np.where(te)[0], p_ml=fit_predict(X[tr], y[tr], X[te]),
                p_cl=clim_prob(doy[tr], y[tr], doy[te]), cut_ml=cut_ml, cut_cl=cut_cl, k=k)


def bootstrap(y, yes_a, yes_b, seasons, rng):
    """90% interval of CSI(a) - CSI(b), resampling whole seasons."""
    us = np.unique(seasons)
    groups = {s: np.where(seasons == s)[0] for s in us}
    diffs = []
    for _ in range(BOOT):
        idx = np.concatenate([groups[s] for s in rng.choice(us, len(us))])
        diffs.append(csi_of(counts(y[idx], yes_a[idx])) - csi_of(counts(y[idx], yes_b[idx])))
    diffs = np.array([d for d in diffs if d == d])
    return [round(float(np.quantile(diffs, 0.05)), 4), round(float(np.quantile(diffs, 0.95)), 4)]


def reliability(y, p, bins=10):
    out = []
    for i in range(bins):
        sel = (p >= i / bins) & ((p < (i + 1) / bins) if i < bins - 1 else (p <= 1))
        if sel.any():
            out.append(dict(bin=f"{i / bins:.1f}-{(i + 1) / bins:.1f}", n=int(sel.sum()),
                            mean_p=round(float(p[sel].mean()), 4), observed=round(float(y[sel].mean()), 4)))
    return out


def run_mode(df, mode, feats, n_jobs=4):
    d = df[df[f"y_{mode}"].notna()].reset_index(drop=True)
    X, y = d[feats].to_numpy(float), d[f"y_{mode}"].to_numpy(int)
    doy = pd.to_datetime(d["valid"]).dt.dayofyear.to_numpy()
    seasons, base = d["season"].to_numpy(), d[f"base_{mode}"].to_numpy()
    kmax = 5 if mode in CORE_MODES else 2
    folds = Parallel(n_jobs=n_jobs)(delayed(outer_fold)(X, y, doy, base, seasons, s, kmax)
                                    for s in np.unique(seasons))
    p_ml, p_cl = np.empty(len(y)), np.empty(len(y))
    yes = {k: np.zeros(len(y), bool) for k in ("ml", "climatology", "members")}
    for f in folds:
        i = f["idx"]
        p_ml[i], p_cl[i] = f["p_ml"], f["p_cl"]
        yes["ml"][i], yes["climatology"][i] = f["p_ml"] >= f["cut_ml"], f["p_cl"] >= f["cut_cl"]
        yes["members"][i] = base[i] >= f["k"]
    rng = np.random.default_rng(SEED)
    rep = dict(events=int(y.sum()), rows=len(y), too_few_events=bool(y.sum() < MIN_EVENTS),
               folds=[dict(season=f["season"], cut_ml=f["cut_ml"], cut_climatology=f["cut_cl"], k=f["k"])
                      for f in folds])
    for lead in ("all", 1, 2):
        sel = np.ones(len(y), bool) if lead == "all" else d["lead"].to_numpy() == lead
        r = {k: scores(y[sel], v[sel]) for k, v in yes.items()}
        bs_ml, bs_cl = np.mean((p_ml[sel] - y[sel]) ** 2), np.mean((p_cl[sel] - y[sel]) ** 2)
        r["brier_skill_vs_climatology"] = round(float(1 - bs_ml / bs_cl), 4) if bs_cl else None
        r["ml_minus_climatology_csi_90"] = bootstrap(y[sel], yes["ml"][sel], yes["climatology"][sel], seasons[sel], rng)
        r["ml_minus_members_csi_90"] = bootstrap(y[sel], yes["ml"][sel], yes["members"][sel], seasons[sel], rng)
        if lead == "all":
            r["reliability"] = reliability(y, p_ml)
        rep[f"lead_{lead}"] = r
    # freeze: refit on everything; cut-off from the outer leave-one-season-out predictions
    model = HistGradientBoostingClassifier(**CLF).fit(X, y)
    frozen = dict(mode=mode, features=feats, clf=CLF, model=model, cut_ml=best_cut(y, p_ml),
                  cut_climatology=best_cut(y, p_cl), k_members=best_k(y, base, kmax), kmax=kmax,
                  climatology=dict(doy=doy.tolist(), y=y.tolist()))
    return rep, frozen


def main():
    df = pd.read_csv(TABLE)
    assert set(df["archive"]) == {"reforecast"}, "development fit reads the reforecast table only"
    feats = features(df)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    table_sha = hashlib.sha256(TABLE.read_bytes()).hexdigest()
    report = dict(design="ML_ROADMAP.md 'Step 4 design'", code_commit=commit, table=str(TABLE.relative_to(ROOT)),
                  table_sha256=table_sha, features=feats, modes={})
    frozen_dir = OUT / "frozen"
    frozen_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for mode in T.MODES:
        rep, frozen = run_mode(df, mode, feats)
        report["modes"][mode] = rep
        blob = pickle.dumps(frozen, protocol=5)
        (frozen_dir / f"{mode}.pkl").write_bytes(blob)
        hashes[mode] = dict(sha256=hashlib.sha256(blob).hexdigest(), cut_ml=frozen["cut_ml"],
                            cut_climatology=frozen["cut_climatology"], k_members=frozen["k_members"])
        a = rep["lead_all"]
        print(mode, "csi ml/clim/members", round(a["ml"]["csi"], 3), round(a["climatology"]["csi"], 3),
              round(a["members"]["csi"], 3), "bss", a["brier_skill_vs_climatology"], flush=True)
    (OUT / "dev_report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    (frozen_dir / "manifest.json").write_text(json.dumps(dict(
        frozen_from_commit=commit, table_sha256=table_sha, features=feats, clf=CLF, models=hashes,
        sklearn=__import__("sklearn").__version__, note="Frozen before the operational test table is built."),
        indent=1) + "\n")


if __name__ == "__main__":
    main()
