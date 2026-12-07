"""What has actually happened so far: recent ASOS reports for the analysis digest (owner request 2026-12-06).

Design, written before looking at any output:
- Stations: the six fixed6 airports (KSTL, KSUS, KBLV, KSET, KALN, KCPS); source: IEM ASOS METAR archive.
- Weather now: each station's latest report (routine or special) within the last 2 hours: its time (Central),
  present-weather codes with intensity (e.g. -RA, TSRA, +RA, BR), or "none reported". A station with no report
  in 2 hours is listed as "no recent report", never as dry.
- Rain so far: sums of the hourly P group from ROUTINE reports only, over the last 1, 3, 6 and 24 hours. A
  routine report without a P group counts as no measurable precipitation (the standard METAR convention);
  hours with no routine report are counted as missing and reported, never filled. PNO (sensor not operating)
  or an impossible amount (> 4 in/h, Q14 rule) makes that station's totals unavailable for the window.
  Trace is not in the P group and is shown as 0.00.
- Thunder or fog in the last 6 hours: any report with TS / FG at the station.
These are observations; they never alter forecast counts, scores or archives.

Backup (design 2026-12-07, written before any backup output): when the IEM fetch fails (19:40-23:30 UTC
2026-12-06 outage), read each station's latest report from the NWS API (stations/{id}/observations/latest,
rawMessage). The backup gives WEATHER NOW only (same 2-hour freshness rule, same present-weather parsing).
Rain totals are reported as "unavailable (backup source)": the NWS feed does not mark routine vs special
reports reliably, and inferring it from report minutes would assume station clocks. Thunder/fog flags use
only that latest report and say so.
"""
import datetime as dt
import re
import urllib.request
from zoneinfo import ZoneInfo

import asos_observed as A
import asos_live as L
import net_retry

CT = ZoneInfo("America/Chicago")
STATIONS = ("KSTL", "KSUS", "KBLV", "KSET", "KALN", "KCPS")
WINDOWS = (1, 3, 6, 24)


def ct(t):
    return t.astimezone(CT).strftime("%a %-I:%M %p")


def wx_codes(metar):
    body = metar.partition(" RMK ")[0]
    body = re.sub(r"^.*?\d{6}Z ", "", body)
    return [t for t in body.split() if A.WX.match(t) and not t.startswith("VC")]


def summarize(rows, now):
    """rows: dicts with station, valid ('YYYY-MM-DD HH:MM' UTC), kind ('routine'|'special'), metar."""
    seen, by_st = set(), {s: [] for s in STATIONS}
    for r in rows:
        key = (r["station"], r["valid"], r["metar"])
        if r["station"] not in by_st or key in seen:
            continue
        seen.add(key)
        t = dt.datetime.strptime(r["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
        if t > now or t < now - dt.timedelta(hours=26):
            continue
        m = re.search(r"\d{6}Z (.*)$", r["metar"])
        if not m:
            continue
        by_st[r["station"]].append((t, r["kind"] == "routine", A.parse_metar(m.group(1)), wx_codes(r["metar"])))
    out = {}
    for s, reps in by_st.items():
        reps.sort(key=lambda x: x[0])
        recent = [x for x in reps if x[0] >= now - dt.timedelta(hours=2)]
        st = {}
        if recent:
            t, _, _, codes = recent[-1]
            st["latest_report_ct"] = ct(t)
            st["weather_now"] = " ".join(codes) or "none reported"
        else:
            st["weather_now"] = "no recent report"
        rain = {}
        for h in WINDOWS:
            win = [x for x in reps if x[1] and x[0] > now - dt.timedelta(hours=h)]
            hours_seen = {x[0].replace(minute=0) for x in win}
            if any(x[2]["pno"] or x[2]["precip_invalid"] for x in win):
                rain[f"last_{h}h"] = "unavailable (sensor flag)"
                continue
            if not win:
                rain[f"last_{h}h"] = "no routine reports"
                continue
            total = sum(x[2]["precip_in"] or 0 for x in win)
            missing = max(0, h - len(hours_seen))
            rain[f"last_{h}h"] = f"{total:.2f} in" + (f" ({missing} of {h} hourly reports missing)" if missing else "")
        st["rain"] = rain
        six = [x for x in reps if x[0] > now - dt.timedelta(hours=6)]
        st["thunder_last_6h"] = any("TS" in c for x in six for c in x[3])
        st["fog_last_6h"] = any("FG" in c and "MIFG" not in c for x in six for c in x[3])
        out[s] = st
    return {"as_of_ct": ct(now), "source": "ASOS METAR via Iowa Environmental Mesonet", "stations": out}


def quick_get(url, timeout=25):
    """Fail fast: the analysis job must finish even when the source is down (2026-12-06 outage)."""
    req = urllib.request.Request(url, headers={"User-Agent": L.AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch(now):
    rows = []
    start, end = (now - dt.timedelta(days=2)).date(), (now + dt.timedelta(days=1)).date()
    for kind, rt in L.KINDS.items():
        url = L.request_url(start, end, rt)
        rows += L.parse_rows(net_retry.retry(lambda: quick_get(url), tries=2, waits=(5,)), kind)
    return rows


NWS_LATEST = "https://api.weather.gov/stations/{st}/observations/latest"


def backup_summary(latest, now):
    """latest: {station: (timestamp_iso or None, rawMessage or None)} from the NWS API."""
    out = {}
    for s in STATIONS:
        ts, raw = latest.get(s, (None, None))
        st = {"rain": {f"last_{h}h": "unavailable (backup source)" for h in WINDOWS}}
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None
        if t and raw and now - dt.timedelta(hours=2) <= t <= now:
            codes = [c for c in raw.partition(" RMK ")[0].split() if A.WX.match(c) and not c.startswith("VC")]
            st["latest_report_ct"] = ct(t)
            st["weather_now"] = " ".join(codes) or "none reported"
            st["thunder_in_latest_report"] = any("TS" in c for c in codes)
        else:
            st["weather_now"] = "no recent report"
        out[s] = st
    return {"as_of_ct": ct(now), "source": "NWS API latest reports (backup: weather now only, no rain totals)",
            "stations": out}


def fetch_backup():
    import json
    latest = {}
    for s in STATIONS:
        try:
            req = urllib.request.Request(NWS_LATEST.format(st=s), headers={"User-Agent": L.AGENT,
                                                                           "Accept": "application/geo+json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                p = json.loads(r.read().decode("utf-8", "replace")).get("properties") or {}
            latest[s] = (p.get("timestamp"), p.get("rawMessage"))
        except Exception:  # noqa: BLE001 - a station that fails is "no recent report", never dry
            latest[s] = (None, None)
    return latest


def so_far(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        return summarize(fetch(now), now)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::IEM observations failed ({type(e).__name__}); using the NWS API backup")
        b = backup_summary(fetch_backup(), now)
        if all(v["weather_now"] == "no recent report" for v in b["stations"].values()):
            raise
        return b
