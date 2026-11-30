"""Why heavy storms are missed: descriptive only, no fitting.

For each storm with a station >= 4" (combined ring predictions), take the
largest forecast cold liquid x 10 over its heavy stations and bin it. Storms
whose forecast liquid is far too low cannot be caught by any snow-ratio model
built on these inputs; the rest is where model work can still gain.
"""
import json
import pandas as pd
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data/storm_total_ring/predictions.csv.gz"


def main():
    d = pd.read_csv(SRC)
    h = d[d.observed_in >= 4]
    g = h.groupby("storm").agg(obs=("observed_in", "max"), liq10=("physical_10to1", "max"),
                               tree=("regime_tree_vertical", "max"))
    g["band"] = pd.cut(g.liq10, [0, 2, 3, 4, float("inf")], right=False).astype(str)
    out = {b: dict(storms=int(len(x)), caught_by_regime_tree_vertical=int((x.tree >= 4).sum()),
                   median_max_observed_in=round(float(x.obs.median()), 2))
           for b, x in g.groupby("band")}
    return dict(source=str(SRC.relative_to(ROOT)), heavy_storms=int(len(g)),
                by_forecast_liquid_x10_in=out,
                note="Forecast liquid x10 is the largest over each storm's >= 4\" stations. Descriptive only.")


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
