import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gefs_stations_wide as W
import gefs_stations as S
import gefs_station_profiles as P
import regional_archive as src


def test_manifest_frozen_and_consistent():
    m = W.manifest()
    inner = {p["label"] for p in json.loads((W.ROOT / "data/gefs_stations/manifest.json").read_text())["points"]}
    ids = [s["id"] for s in m["stations"]]
    assert len(ids) == len(set(ids)) and not set(ids) & inner
    assert {s["point_index"] for s in m["stations"]} == set(range(len(m["points"])))
    rep = {s["id"]: s["point_index"] for s in m["stations"]}
    assert all(rep[p["label"]] == i for i, p in enumerate(m["points"]))     # each point is one of its own stations
    assert all(W.INNER_MI < src.distance(p["lat"], p["lon"]) <= W.OUTER_MI for p in m["points"])


def test_validate_requires_both_halves():
    m = W.manifest()
    n = len(m["points"])
    core = [dict(member=mem, lead_hours=l, field=f, units="x", values=[1.0 if f == "precip24" else 270.0] * n)
            for mem, l, f in sorted(S.EXPECTED)]
    s = dict(schema=1, date="20000105", fingerprint=m["fingerprint"], attempts=1, core_rows=core, profile_rows=[],
             errors=[], core_ok=True, profile_ok=False, core_complete=False)
    assert W.validate(s, m)["core_complete"] is False
    s["core_complete"] = True
    try:
        W.validate(s, m)
        assert False, "complete flag must need both halves"
    except ValueError:
        pass
