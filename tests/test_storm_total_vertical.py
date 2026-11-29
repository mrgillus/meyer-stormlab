import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import storm_total_vertical as V


def look_for(members, steps, warm_step):
    look = {}
    for m in members:
        for s in steps:
            base = {"t925": 270.0, "t800": 268.0, "t700": 265.0, "t600": 258.0,
                    "q700": 0.003, "w850": -0.2, "w700": -0.5, "pwat": 15.0}
            if s == warm_step:
                base["t800"] = 276.15          # +3 C warm nose
            for f, v in base.items():
                look[(m, s, f)] = [v, v]
    return look


def test_warm_nose_and_precip_weighting():
    members = ["c00", "p01"]
    look = look_for(members, (12, 24, 36, 48), warm_step=36)
    # all precip on day 2 (steps 36, 48): one warm step of two -> share 0.5
    f = V.vertical_features(look, members, 1, 2, [0.0, 10.0])
    assert np.isclose(f["warm_layer_max_c"], 3.0)
    assert np.isclose(f["warm_member_share"], 0.5)
    assert np.isclose(f["q700_max_gkg"], 3.0)
    assert np.isclose(f["w700_min"], -0.5)
    # all precip on day 1: no warm layer weighted in
    g = V.vertical_features(look, members, 0, 2, [10.0, 0.0])
    assert g["warm_member_share"] == 0 and g["warm_layer_pw_c"] < 0
    assert set(f) == set(V.VERTICAL)
