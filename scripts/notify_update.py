"""Phone notification when a forecast product actually refreshes.

Run after a publishing workflow finishes. Compares the published file at the
commit the workflow started from (BASE_SHA) with origin/main, and sends one
ntfy message only when the product carries new model data:

  events  data/events/index.json          new guidance capture (source_latest_capture)
  ml      data/regional_live_v2/status.json new GEFS initialization scored

No secret configured -> prints the message and exits 0 (nothing is sent).
Percentages are the share of models showing the weather, not probabilities.
"""
from __future__ import annotations
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
SITE = "https://mrgillus.github.io/meyer-stormlab/"
FILES = {"events": "data/events/index.json", "ml": "data/regional_live_v2/status.json"}
MAX_EVENTS = 3


def git_json(rev, path):
    try:
        return json.loads(subprocess.run(["git", "show", f"{rev}:{path}"], check=True,
                                         capture_output=True, text=True).stdout)
    except (subprocess.CalledProcessError, ValueError):
        return None


def local(ts):
    return dt.datetime.fromisoformat(ts).astimezone(CT)


def clock(ts):
    t = local(ts)
    return t.strftime("%-I:%M %p").replace(":00 ", " ") + " " + t.tzname()


def day_label(date, today):
    d = dt.date.fromisoformat(date)
    n = (d - today).days
    return "today" if n <= 0 else "tomorrow" if n == 1 else d.strftime("%a %b %-d")


def top_share(index, group):
    """(kind, pct) of the group's mode with the highest latest model share, live modes only."""
    modes = {m["id"]: m for m in index.get("events", [])}
    best = None
    for mid in group.get("mode_ids", []):
        m = modes.get(mid)
        if not m or m.get("status") != "in_latest_capture" or not m.get("assessments"):
            continue
        pct = m["assessments"][-1].get("support_pct")
        if isinstance(pct, (int, float)) and (best is None or pct > best[2]):
            best = (mid, m.get("kind", "weather"), pct)
    return best


KIND_NAMES = {"light_snow": "flurries", "warm_night": "warm night", "cold_night": "cold night",
              "warm_day": "warm day", "cold_day": "cold day", "heat_stress": "heat", "cold_stress": "cold"}


def events_message(new, old, today):
    if not new or new.get("source_latest_capture") == (old or {}).get("source_latest_capture"):
        return None
    prior = {m["id"]: m for m in (old or {}).get("events", [])}
    lines = []
    for g in sorted(new.get("event_groups", []), key=lambda g: g["start_date"]):
        if g.get("end_date", "") < today.isoformat() or g.get("status") != "in_latest_capture":
            continue
        best = top_share(new, g)
        if not best:
            continue
        mid, kind, pct = best
        was = (prior.get(mid, {}).get("assessments") or [{}])[-1].get("support_pct")
        trend = "" if not isinstance(was, (int, float)) or abs(pct - was) < 25 else f" (was {was:.0f}%)"
        lines.append(f"{g['name']} · {day_label(g['start_date'], today)} · "
                     f"{KIND_NAMES.get(kind, kind).capitalize()} {pct:.0f}%{trend}")
        if len(lines) == MAX_EVENTS:
            break
    body = "\n".join(lines) if lines else "No weather events tracked in the forecast range."
    return dict(title="StormLab forecast updated",
                body=f"New guidance from {clock(new['source_latest_capture'])}.\n{body}\n"
                     "% = share of models showing it, not a probability.",
                tags="cloud")


def ml_message(new, old):
    def inits(s):
        return {w.get("initialization_utc") for w in (s or {}).get("windows", [])
                if w.get("status") == "research_only"}
    fresh = sorted(inits(new) - inits(old))
    if not fresh:
        return None
    init = fresh[-1]
    run = dt.datetime.strptime(init, "%Y%m%dT%HZ")
    lines = []
    for w in sorted(new["windows"], key=lambda w: w["lead_hours"]):
        if w.get("initialization_utc") != init or not w.get("mappings"):
            continue
        pts = w["mappings"][0].get("points", [])
        vals = [p["rf_inches"] for p in pts if isinstance(p.get("rf_inches"), (int, float))]
        if vals:
            top = max(vals)
            amount = "under 0.1\"" if top < 0.05 else f"up to {top:.1f}\""
            lines.append(f"+{w['lead_hours']}h: {amount} snow across {len(vals)} stations")
    return dict(title="StormLab GEFS ML forecast updated",
                body=f"GEFS {run:%HZ %b %-d} run scored.\n" + "\n".join(lines) +
                     "\nResearch-only model, not yet validated.",
                tags="snowflake")


RETRY_WAITS = (15, 45)  # seconds; ntfy answered 429 once on 2026-12-15 and the next run went through


def send(msg, topic, server, waits=RETRY_WAITS, sleep=time.sleep, opener=urllib.request.urlopen):
    """Post once; on 429 (rate limit) or a 5xx, wait and try again, at most len(waits) more times."""
    for attempt in range(len(waits) + 1):
        req = urllib.request.Request(server.rstrip("/") + "/" + topic, data=msg["body"].encode(),
                                     headers={"Title": msg["title"], "Tags": msg["tags"], "Click": SITE})
        try:
            with opener(req, timeout=20) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if attempt == len(waits) or not (e.code == 429 or e.code >= 500):
                raise
            print(f"ntfy answered {e.code}; retrying in {waits[attempt]} s")
            sleep(waits[attempt])


def main(product, test=False):
    base = os.environ.get("BASE_SHA") or "HEAD~1"
    new, old = git_json("origin/main", FILES[product]), git_json(base, FILES[product])
    if test:
        old = None  # treat the current published data as new
    today = dt.datetime.now(CT).date()
    msg = events_message(new, old, today) if product == "events" else ml_message(new, old)
    if msg and test:
        msg["title"] = "[Test] " + msg["title"]
    if not msg:
        print("No new model data published; no notification.")
        return 0
    print(msg["title"] + "\n" + msg["body"])
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("NTFY_TOPIC secret not set; nothing sent.")
        return 0
    print("ntfy status", send(msg, topic, os.environ.get("NTFY_SERVER") or "https://ntfy.sh"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], "--test" in sys.argv[2:]))
