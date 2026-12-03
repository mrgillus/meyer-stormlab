"""Clock-exact observed event-watch modes from hourly ASOS reports.

Source: NOAA Integrated Surface Database (Global Hourly) on its AWS mirror,
one CSV per station-year. Only the raw METAR text carried in each FM-15
(routine) / FM-16 (special) record is parsed, so a live METAR feed can be
run through the same parser later.

Each report has a UTC timestamp, so days are Central-time calendar days
(America/Chicago) with no assumption about any observer's clock. Hourly
precipitation is the METAR P group of routine reports, assigned to the
local day of the report time. A day with fewer than MIN_ROUTINE routine
reports is missing for that station: every mode is None, never zero.

Observed modes, matching scripts/event_watch.py where an observation exists:
  rain            liquid precip in hours reporting rain/drizzle (not snow/pellets) >= 0.25 in
  precipitation   all precip >= 1.25 in
  wind            peak gust >= 45 mph
  thunderstorm    TS reported at the station (VCTS excluded)
  fog             FG or FZFG reported (mist BR, shallow MIFG, patches BCFG/PRFG excluded)
  drizzle         DZ reported
  ice             FZRA / FZDZ reported
  light_snow      falling SN / SG reported (blowing/drifting snow alone excluded)
  tmax_f, tmin_f  extremes of hourly and 6-hour max/min groups
Accumulating snow (>= 2 in) is not observable here and stays on GHCN event totals.
Research data only.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import re
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/asos_observed"
SOURCE = "https://noaa-global-hourly-pds.s3.amazonaws.com/{year}/{station}.csv"
CT = ZoneInfo("America/Chicago")
STATIONS = {  # ISD id: (ICAO, name)
    "72434013994": ("KSTL", "St. Louis Lambert"),
    "72434503966": ("KSUS", "Spirit of St. Louis"),
    "72433813802": ("KBLV", "Scott AFB / Belleville"),
    "72434753904": ("KSET", "St. Charles County"),
    "72439503958": ("KALN", "St. Louis Regional / Alton"),
    "72531403960": ("KCPS", "St. Louis Downtown"),
    "72016900116": ("KFYG", "Washington Regional"),
}
MIN_ROUTINE = 20
MAX_HOURLY_IN = 4.0      # Q14: an hourly P group above this is invalid (ML_ROADMAP "Observed-archive QC")
KT_TO_MPH = 1.150779
THRESH = dict(rain=0.25, precipitation=1.25, wind_mph=45.0)
MODES = ("rain", "precipitation", "wind", "thunderstorm", "fog", "drizzle", "ice", "light_snow")

WX = re.compile(r"^(?:\+|-|VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)*(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS)+$|^(?:\+|-)?TS$")


def temp_group(s):
    """RMK temperature in tenths: sign digit + 3 digits."""
    return (-1 if s[0] == "1" else 1) * int(s[1:4]) / 10


def parse_metar(text):
    """Fields from one METAR/SPECI string; missing fields are None."""
    body, _, rmk = text.partition(" RMK ")
    toks = body.split()
    out = dict(gust_kt=None, temp_c=None, wx=set(), precip_in=None, max6_c=None, min6_c=None,
               precip_invalid=False, pno=False)
    for t in toks:
        m = re.fullmatch(r"(?:\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT", t)
        if m:
            out["gust_kt"] = int(m.group(2)) if m.group(2) else None
            continue
        m = re.fullmatch(r"(M?)(\d{2})/(M?\d{2})?", t)
        if m and out["temp_c"] is None:
            out["temp_c"] = (-1 if m.group(1) else 1) * int(m.group(2))
            continue
        if WX.match(t) and not t.startswith("VC"):
            out["wx"].add(t.lstrip("+-"))
    for t in rmk.split():
        if re.fullmatch(r"T[01]\d{3}[01]\d{3}", t):
            out["temp_c"] = temp_group(t[1:5])
        elif re.fullmatch(r"P\d{4}", t):
            out["precip_in"] = int(t[1:]) / 100
            if out["precip_in"] > MAX_HOURLY_IN:            # Q14 rule 2: impossible hourly amount
                out["precip_invalid"] = True
        elif t == "PNO":                                     # Q14 rule 3: precipitation sensor not operating
            out["pno"] = True
        elif re.fullmatch(r"1[01]\d{3}", t):
            out["max6_c"] = temp_group(t[1:])
        elif re.fullmatch(r"2[01]\d{3}", t):
            out["min6_c"] = temp_group(t[1:])
    return out


def has(wx, *parts):
    return any(any(p in w for p in parts) for w in wx)


def falling_snow(wx):
    """SN/SG as precipitation; blowing or drifting snow alone is not snowfall."""
    return any(("SN" in w or "SG" in w) and not w.startswith(("BL", "DR")) for w in wx)


def full_fog(wx):
    """FG or FZFG; shallow (MI), patches (BC) and partial (PR) fog excluded."""
    return any(w in ("FG", "FZFG") for w in wx)


def reports_from_isd(rows):
    """(utc datetime, routine?, parsed METAR) for FM-15/FM-16 records carrying METAR text."""
    out = []
    for r in rows:
        kind = r.get("REPORT_TYPE", "").strip()
        if kind not in ("FM-15", "FM-16"):
            continue
        m = re.search(r"(?:METAR|SPECI) \S+ \d{6}Z (.*)$", r.get("REM", ""))
        if not m:
            continue
        t = dt.datetime.fromisoformat(r["DATE"]).replace(tzinfo=dt.timezone.utc)
        out.append((t, kind == "FM-15", parse_metar(m.group(1))))
    return out


def one_routine_per_hour(reports):
    """Q14 rule 1: keep as routine only the report flagged routine with the latest minute in :45-:59 of each
    clock hour; every other report counts only for weather, gusts and temperatures."""
    best = {}
    for i, (t, routine, p) in enumerate(reports):
        if routine and 45 <= t.minute <= 59:
            key = t.astimezone(dt.timezone.utc).strftime("%Y%m%d%H")
            if key not in best or t > reports[best[key]][0]:
                best[key] = i
    keep = set(best.values())
    return [(t, i in keep, p) for i, (t, routine, p) in enumerate(reports)]


def daily(reports):
    """{local date: day record} from parsed reports."""
    days = {}
    for t, routine, p in one_routine_per_hour(reports):
        d = days.setdefault(t.astimezone(CT).date(), dict(routine=0, precip=0.0, rain=0.0, gust=None, temps=[], wx=set(), bad_precip=False))
        d["wx"] |= p["wx"]
        if p["gust_kt"] is not None:
            d["gust"] = max(d["gust"] or 0, p["gust_kt"])
        for k in ("temp_c", "max6_c", "min6_c"):
            if p[k] is not None:
                d["temps"].append(p[k])
        if routine:
            d["routine"] += 1
            if p["precip_invalid"] or p["pno"]:
                d["bad_precip"] = True
            if p["precip_in"] is not None and not p["precip_invalid"]:
                d["precip"] += p["precip_in"]
                if has(p["wx"], "RA", "DZ") and not falling_snow(p["wx"]) and not has(p["wx"], "PL"):
                    d["rain"] += p["precip_in"]
    out = {}
    for day, d in days.items():
        if d["routine"] < MIN_ROUTINE:
            out[day] = dict(complete=False, **{k: None for k in MODES}, tmax_f=None, tmin_f=None,
                            precip_in=None, peak_gust_mph=None)
            continue
        f = lambda c: round(c * 9 / 5 + 32, 1)
        gust = None if d["gust"] is None else round(d["gust"] * KT_TO_MPH, 1)
        out[day] = dict(complete=True, rain=d["rain"] >= THRESH["rain"], precipitation=d["precip"] >= THRESH["precipitation"],
                        wind=gust is not None and gust >= THRESH["wind_mph"],
                        thunderstorm=has(d["wx"], "TS"), fog=full_fog(d["wx"]), drizzle=has(d["wx"], "DZ"),
                        ice=has(d["wx"], "FZRA", "FZDZ"), light_snow=falling_snow(d["wx"]),
                        tmax_f=f(max(d["temps"])) if d["temps"] else None, tmin_f=f(min(d["temps"])) if d["temps"] else None,
                        precip_in=round(d["precip"], 2), peak_gust_mph=gust)
        if d["bad_precip"]:                                  # missing, not zero (Q14 rules 2-3)
            out[day].update(rain=None, precipitation=None, precip_in=None)
    return out


def fetch(station, year):
    url = SOURCE.format(year=year, station=station)
    with urllib.request.urlopen(url, timeout=120) as r:
        raw = r.read()
    return raw, dict(url=url, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def main(years):
    OUT.mkdir(parents=True, exist_ok=True)
    rows, files = [], []
    for station, (icao, name) in STATIONS.items():
        reports = []
        for year in years:
            try:
                raw, meta = fetch(station, year)
            except Exception as e:  # missing station-year: recorded, not filled
                files.append(dict(station=icao, year=year, error=str(e)[:120]))
                continue
            files.append(dict(station=icao, year=year, **meta))
            reports += reports_from_isd(csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))))
            print(icao, year, meta["bytes"], flush=True)
        # Files are split by UTC year; pool them so Central-time days at the year edge are whole.
        first, last = dt.date(min(years), 1, 1), dt.date(max(years), 12, 31)
        for day, d in sorted(daily(reports).items()):
            if first <= day <= last:
                rows.append(dict(station=icao, date=day.isoformat(), **d))
    keys = ["station", "date", "complete", *MODES, "tmax_f", "tmin_f", "precip_in", "peak_gust_mph"]
    with gzip.open(OUT / "daily.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    # Q14 rule 4: list station-years whose total is under half the median of the other stations (not changed).
    tot = {}
    for r in rows:
        if r["complete"] and r["precip_in"] is not None:
            tot.setdefault((r["station"], r["date"][:4]), [0.0, 0])
            tot[(r["station"], r["date"][:4])][0] += r["precip_in"]
            tot[(r["station"], r["date"][:4])][1] += 1
    low = []
    for (st, yr), (t, n) in sorted(tot.items()):
        others = sorted(v[0] for (s2, y2), v in tot.items() if y2 == yr and s2 != st and v[1] >= 300)
        if n >= 300 and others and t < 0.5 * others[len(others) // 2]:
            low.append(dict(station=st, year=yr, total_in=round(t, 1), others_median_in=round(others[len(others) // 2], 1)))
    (OUT / "manifest.json").write_text(json.dumps(dict(
        qc=dict(rules='ML_ROADMAP.md "Observed-archive QC (Q14)"', max_hourly_in=MAX_HOURLY_IN,
                low_station_years=low),
        schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), source=SOURCE,
        stations={icao: dict(isd=k, name=n) for k, (icao, n) in STATIONS.items()},
        day="America/Chicago calendar day", min_routine_reports=MIN_ROUTINE, thresholds=THRESH,
        files=files, station_days=len(rows), notes=__doc__.strip().splitlines()[0]), indent=1) + "\n")


if __name__ == "__main__":
    a, b = (int(x) for x in (sys.argv[1:3] if len(sys.argv) > 2 else (2000, 2025)))
    main(range(a, b + 1))
