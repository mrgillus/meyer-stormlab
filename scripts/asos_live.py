"""Live hourly ASOS reports for prospective verification of event-watch forecasts.

NOAA's AWS Global Hourly mirror ends in August 2025, so recent days come from
the Iowa Environmental Mesonet ASOS archive (raw METAR text, UTC timestamps),
requested separately for routine (report_type=3) and special (report_type=4)
reports. The raw METARs are kept in monthly files (data/asos_observed/live_metar),
deduplicated, never rewritten except to add reports, and daily modes are
recomputed from them with exactly the parser used for the historical archive
(asos_observed.daily), so live and historical labels follow the same rules.
Research data only; nothing here is displayed.
"""
from __future__ import annotations
import csv
import datetime as dt
import gzip
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
import asos_observed as A

ROOT = Path(__file__).resolve().parents[1]
OUT = A.OUT
RAW = OUT / "live_metar"
SOURCE = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
DAYS = 21
KINDS = {"routine": 3, "special": 4}
AGENT = "meyer-stormlab-research/1.0 (daily batch, GitHub Actions)"


def get(url, tries=5):
    """GET with a plain User-Agent; on 429/5xx wait (Retry-After if given) and retry."""
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=120) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or k == tries - 1:
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(int(wait) if wait and wait.isdigit() else 30 * (k + 1))


def request_url(start, end, report_type):
    q = [("station", icao[1:]) for icao, _ in A.STATIONS.values()]
    q += [("data", "metar"), ("tz", "Etc/UTC"), ("format", "onlycomma"), ("latlon", "no"),
          ("missing", "M"), ("trace", "T"), ("report_type", str(report_type)),
          ("year1", start.year), ("month1", start.month), ("day1", start.day),
          ("year2", end.year), ("month2", end.month), ("day2", end.day)]
    return SOURCE + "?" + urllib.parse.urlencode(q)


def parse_rows(text, kind):
    """IEM CSV (station, valid, metar) -> raw rows."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("metar") and r.get("valid") and r["metar"] != "M":
            out.append(dict(station="K" + r["station"].strip(), valid=r["valid"].strip(), kind=kind, metar=r["metar"].strip()))
    return out


def to_reports(rows):
    reps = []
    for r in rows:
        m = re.search(r"\d{6}Z (.*)$", r["metar"])
        if not m:
            continue
        t = dt.datetime.strptime(r["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
        reps.append((r["station"], t, r["kind"] == "routine", A.parse_metar(m.group(1))))
    return reps


def read_raw(path):
    if not path.exists():
        return []
    with gzip.open(path, "rt", newline="") as f:
        return list(csv.DictReader(f))


def merge_raw(rows):
    """Add new reports to monthly files; returns {month: all rows}."""
    RAW.mkdir(parents=True, exist_ok=True)
    by_month = {}
    for r in rows:
        by_month.setdefault(r["valid"][:7], []).append(r)
    merged = {}
    for month, new in by_month.items():
        path = RAW / f"{month}.csv.gz"
        old = read_raw(path)
        seen = {(r["station"], r["valid"], r["kind"], r["metar"]) for r in old}
        add = [r for r in new if (r["station"], r["valid"], r["kind"], r["metar"]) not in seen]
        allrows = sorted(old + add, key=lambda r: (r["station"], r["valid"], r["kind"]))
        if add:
            with gzip.open(path, "wt", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["station", "valid", "kind", "metar"])
                w.writeheader()
                w.writerows(allrows)
        merged[month] = allrows
    return merged


def daily_rows(rows):
    reps = to_reports(rows)
    out = []
    for icao, _ in A.STATIONS.values():
        days = A.daily([(t, routine, p) for s, t, routine, p in reps if s == icao])
        out += [dict(station=icao, date=d.isoformat(), **v) for d, v in sorted(days.items())]
    return out


def main(today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=DAYS)
    fetched, counts = [], {}
    for k, (kind, code) in enumerate(KINDS.items()):
        if k:
            time.sleep(10)                     # be gentle with the shared archive
        rows = parse_rows(get(request_url(start, today + dt.timedelta(days=1), code)), kind)
        counts[kind] = len(rows)
        fetched += rows
    if not counts["routine"]:
        raise RuntimeError("No routine reports returned; leaving published data unchanged")
    merge_raw(fetched)
    months = sorted({p.stem.split(".")[0] for p in RAW.glob("*.csv.gz")})
    allrows = [r for m in months for r in read_raw(RAW / f"{m}.csv.gz")]
    rows = daily_rows(allrows)
    keys = ["station", "date", "complete", *A.MODES, "tmax_f", "tmin_f", "precip_in", "peak_gust_mph"]
    with gzip.open(OUT / "live_daily.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    (OUT / "live_status.json").write_text(json.dumps(dict(
        schema=1, generated_at=dt.datetime.now(dt.timezone.utc).isoformat(), source=SOURCE,
        window=[start.isoformat(), today.isoformat()], reports_fetched=counts,
        raw_months=months, station_days=len(rows), complete_station_days=sum(r["complete"] for r in rows),
        parser="asos_observed.daily (same rules as the historical archive)",
        note="Research only; not displayed."), indent=1) + "\n")
    return counts


if __name__ == "__main__":
    print(main())
