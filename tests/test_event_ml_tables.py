import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import event_ml_tables as T  # noqa: E402
import gefs_mode_fields as G  # noqa: E402

BASE = {"apcp": 0.0, "tmax": 300.0, "tmin": 290.0, "cape": 0.0, "cin": 0.0, "gust": 5.0, "spfh2": 0.008,
        "t2m": 295.0, "u10": 2.0, "v10": 0.0, "mslp": 101500.0, "hlcy": 0.0, "tcdc": 20.0, "hpbl": 800.0,
        "pwat": 20.0, "t850": 285.0, "t925": 290.0, "u850": 5.0, "v850": 0.0, "u500": 15.0, "v500": 0.0}


def shard(over=None):
    over = over or {}
    rows = [dict(member=m, field=f, hour=h, values=list(over.get((f, m, h), [BASE[f]] * 6)))
            for m, f, h, _ in G.wanted()]
    return dict(archive="reforecast", init="20100110", fingerprint=G.FINGERPRINT, points=list(G.POINTS),
                rows=rows, complete=True)


def test_two_rows_and_label_lookup():
    rows = T.day_rows(shard(), {("rain", "2010-01-10"): True})
    assert [r["lead"] for r in rows] == [1, 2]
    assert rows[0]["valid"] == "2010-01-10" and rows[0]["season"] == 2009
    assert rows[0]["y_rain"] == 1 and math.isnan(rows[1]["y_rain"])        # missing label stays missing
    assert math.isnan(rows[0]["apcp_prevday"]) and rows[1]["apcp_prevday"] == 0


def test_day_total_uses_only_that_days_windows():
    over = {("apcp", "c00", 18): [25.4] * 6, ("apcp", "c00", 48): [12.7] * 6}  # 1" day 1, 0.5" day 2
    d1, d2 = T.day_rows(shard(over), {})
    assert d1["apcp_maxmem"] == 1.0 and d1["base_rain"] == 1 and d1["base_precipitation"] == 0
    assert d2["apcp_maxmem"] == 0.5 and d2["apcp_prevday"] == 1.0 / 5


def test_temperature_counts_and_proxy_same_time_and_point():
    over = {("tmin", m, 24): [270.0] * 6 for m in G.CORE_MEMBERS[:3]}
    # ice needs freezing surface and warm 850 mb at the same point and time, plus precipitation
    over[("apcp", "c00", 24)] = [2.0] * 6
    over[("t2m", "c00", 18)] = [272.0] + [280.0] * 5
    over[("t850", "c00", 18)] = [276.0] + [270.0] * 5
    d1, _ = T.day_rows(shard(over), {})
    assert d1["base_freeze"] == 3 and d1["tmin_n32"] == 3
    assert d1["base_ice"] == 1
    over[("t850", "c00", 18)] = [270.0] + [276.0] * 5                    # warm layer at other points only
    d1, _ = T.day_rows(shard(over), {})
    assert d1["base_ice"] == 0


def test_dewpoint_depression_reasonable():
    assert abs(T.dewpoint_c(0.008, 295.0, 101500.0) - 10.7) < 0.5


def test_day1_is_the_central_day_of_the_init_date():
    # 00Z on 2010-01-10 = 18:00 CST on Jan 9; hours 06-30 = 00:00-24:00 CST on Jan 10
    d1, d2 = T.day_rows(shard(), {})
    assert (d1["valid"], d2["valid"]) == ("2010-01-10", "2010-01-11")
