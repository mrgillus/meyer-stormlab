import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import asos_observed as A


def rep(hour_utc, metar, routine=True, day=dt.date(2025, 1, 10)):
    t = dt.datetime.combine(day, dt.time(hour_utc, 51), tzinfo=dt.timezone.utc)
    return (t, routine, A.parse_metar(metar))


def test_parse_metar_fields():
    p = A.parse_metar("31014G41KT 1/2SM +TSRA FG OVC019 04/M01 A3007 RMK AO2 SLP189 P0031 T00391006 10050 20011")
    assert p["gust_kt"] == 41 and p["precip_in"] == 0.31 and p["temp_c"] == 3.9
    assert {"TSRA", "FG"} <= p["wx"] and p["max6_c"] == 5.0 and p["min6_c"] == 1.1


def test_vicinity_and_blowing_snow_and_mist_do_not_count():
    p = A.parse_metar("27010KT 10SM VCTS BLSN BR BCFG CLR 01/M05 A3000 RMK AO2")
    assert not A.has(p["wx"], "TS") and not A.falling_snow(p["wx"]) and not A.full_fog(p["wx"])


def test_daily_modes_and_rain_split():
    # one routine report per hour (Q14 rule 1): hours 14 and 15 carry the rain and snow reports below
    reports = [rep(h, "18010KT 10SM CLR 10/05 A3000 RMK AO2 P0000") for h in range(6, 24) if h not in (14, 15)]
    reports += [rep(h, "18010KT 10SM CLR 10/05 A3000 RMK AO2 P0000", day=dt.date(2025, 1, 11)) for h in range(0, 6)]
    reports += [rep(14, "18012G42KT 2SM -RA BR OVC010 08/07 A2990 RMK AO2 P0020"),
                rep(15, "18012KT 2SM -SN OVC010 00/M01 A2990 RMK AO2 P0010")]
    d = A.daily(reports)[dt.date(2025, 1, 10)]
    assert d["complete"] and d["precip_in"] == 0.3
    assert not d["rain"]            # 0.20 in of rain only; the snow hour's 0.10 is not rain
    assert d["wind"] and d["light_snow"] and not d["fog"]


def test_incomplete_day_is_missing_not_zero():
    d = A.daily([rep(15, "18010KT 10SM CLR 10/05 A3000 RMK AO2 P0000")])
    day = next(iter(d.values()))
    assert day["complete"] is False and day["rain"] is None and day["precip_in"] is None


def test_live_rows_merge_and_daily(tmp_path, monkeypatch):
    import asos_live as L
    monkeypatch.setattr(L, "RAW", tmp_path / "raw")
    csvtext = "station,valid,metar\n" + "".join(
        f"STL,2026-12-{d:02d} {h:02d}:51,KSTL {d:02d}{h:02d}51Z 18010KT 10SM -RA OVC010 10/08 A3000 RMK AO2 P0002\n"
        for d in (1, 2) for h in range(0, 24))
    rows = L.parse_rows(csvtext, "routine")
    assert rows[0]["station"] == "KSTL" and len(rows) == 48
    L.merge_raw(rows)
    again = L.merge_raw(rows)                      # idempotent: nothing duplicated
    assert len(again["2026-12"]) == 48
    days = {(r["station"], r["date"]): r for r in L.daily_rows(again["2026-12"])}
    d = days[("KSTL", "2026-11-30")]               # 00-05 UTC belong to the previous Central day
    assert d["complete"] is False and d["rain"] is None
    d = days[("KSTL", "2026-12-01")]
    assert d["complete"] and d["precip_in"] == 0.48 and d["rain"]   # 06 UTC Dec 1 .. 05 UTC Dec 2


def test_q14_one_routine_per_hour_and_invalid_precip():
    base = [rep(h, "18010KT 10SM CLR 10/05 A3000 RMK AO2") for h in range(6, 24)]
    base += [rep(h, "18010KT 10SM CLR 10/05 A3000 RMK AO2", day=dt.date(2025, 1, 11)) for h in range(0, 6)]
    t0 = base[8][0]
    dup = [(t0.replace(minute=26), True, A.parse_metar("18010KT 2SM -RA OVC010 08/07 A2990 RMK AO2 P0040")),
           (t0.replace(minute=39), True, A.parse_metar("18010KT 2SM -RA OVC010 08/07 A2990 RMK AO2 P0040"))]
    d = A.daily(base + dup)[dt.date(2025, 1, 10)]
    assert d["complete"] and d["precip_in"] == 0.0    # :26/:39 are not the hour's routine report
    bad = [(t0.replace(minute=55), True, A.parse_metar("18010KT 2SM -RA OVC010 08/07 A2990 RMK AO2 P2400"))]
    d = A.daily([r for r in base if r[0] != t0] + bad)[dt.date(2025, 1, 10)]
    assert d["complete"] and d["precip_in"] is None and d["rain"] is None and d["precipitation"] is None
    assert d["thunderstorm"] is False                  # other modes unaffected
    pno = [(t0.replace(minute=55), True, A.parse_metar("18010KT 10SM CLR 10/05 A3000 RMK AO2 PNO"))]
    d = A.daily([r for r in base if r[0] != t0] + pno)[dt.date(2025, 1, 10)]
    assert d["precip_in"] is None
