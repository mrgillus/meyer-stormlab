import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gefs_mode_fields as G


def test_job_count_and_steps():
    jobs = G.wanted()
    assert len(jobs) == 3 * 5 * 8 + 18 * 2 * 4 == 264
    assert ("p04", "apcp", 54, "48-54 hour acc fcst") in jobs
    assert ("p01", "tcdc", 18, "12-18 hour ave fcst") in jobs
    assert ("c00", "cape", 42, "42 hour fcst") in jobs
    assert not any(m == "p02" and f == "cape" for m, f, _, _ in jobs)


def test_urls_per_archive():
    assert G.url_for("reforecast", "20100701", "p01", "u500", 30).endswith(
        "2010/2010070100/p01/Days:1-10/ugrd_pres_abv700mb_2010070100_p01.grib2")
    assert G.url_for("operational", "20230701", "c00", "gust", 18).endswith(
        "gefs.20230701/00/atmos/pgrb2bp5/gec00.t00z.pgrb2b.0p50.f018")
    assert "/gep03." in G.url_for("operational", "20230701", "p03", "apcp", 12)


def test_find_requires_exactly_one_record():
    idx = [(0, 9, ["1", "0", "d", "TMP", "850 mb", "18 hour fcst"]),
           (10, 19, ["2", "10", "d", "TMP", "850 mb", "18 hour fcst"])]
    with pytest.raises(ValueError):
        G.find(idx, "TMP", "850 mb", "18 hour fcst")
    with pytest.raises(ValueError):
        G.find(idx[:1], "TMP", "925 mb", "18 hour fcst")
    assert G.find(idx[:1], "TMP", "850 mb", "18 hour fcst") == idx[0]


def test_init_ranges():
    assert G.inits("reforecast", 2006)[0] == "20060901"
    assert G.inits("reforecast", 2019)[-1] == "20191231" and G.inits("reforecast", 2020) == []
    op = G.inits("operational", 2020)
    assert op[0] == "20201001" and G.inits("operational", 2025)[-1] == "20250824"
