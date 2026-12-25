"""Schedule watchdog: GitHub delays or drops scheduled runs under load (seen 2026-12-03: crons 1-3 h late or
skipped). Each hour, for each watched workflow, dispatch it on main if no run of any kind has been created
within its maximum age and none is queued or running. It only triggers existing workflows; each of them is
already idempotent / add-only, so an extra run publishes nothing new.

Usage (in Actions): GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/repo python schedule_watchdog.py [--dry-run]
"""
from __future__ import annotations
import datetime as dt
import json
import os
import sys
import urllib.request

# workflow file -> maximum age in hours of its newest run (a little above its schedule spacing)
WATCH = {
    "collect.yml": 6.5,            # 03:37 09:37 15:37 21:37
    "event-watch.yml": 6.5,        # after the collector (workflow_run), plus 04:17 10:17 16:17 22:17
    "asos-live.yml": 25,           # 09:41 daily
    "event-ml-shadow.yml": 8,      # 01:23 06:23 13:23 19:23
    "nws-watch.yml": 0.75,         # :07 and :37, each run polls ~30 min
    "storm-total-shadow.yml": 25,  # 07:17 daily
    "event-analysis.yml": 2.5,     # :12 hourly, plus after each event-watch run
}
ACTIVE = {"queued", "in_progress", "waiting", "requested", "pending"}


def decide(runs, max_age_h, now):
    """runs: newest first, each with created_at and status. Returns (dispatch?, reason)."""
    if any(r["status"] in ACTIVE for r in runs):
        return False, "run active"
    if not runs:
        return True, "no runs"
    newest = dt.datetime.fromisoformat(runs[0]["created_at"].replace("Z", "+00:00"))
    age = (now - newest).total_seconds() / 3600
    return (age > max_age_h), f"newest run {age:.1f} h old (max {max_age_h} h)"


def api(path, method="GET", body=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
                                 method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def main(argv):
    dry = "--dry-run" in argv
    now = dt.datetime.now(dt.timezone.utc)
    failed = False
    for wf, max_age in WATCH.items():
        try:
            runs = api(f"actions/workflows/{wf}/runs?per_page=5")["workflow_runs"]
            go, why = decide(runs, max_age, now)
            print(wf, "DISPATCH" if go else "ok", "-", why, flush=True)
            if go and not dry:
                api(f"actions/workflows/{wf}/dispatches", "POST", {"ref": "main"})
        except Exception as e:                                  # one workflow's error must not block the others
            failed = True
            print(wf, "error:", str(e)[:200], flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
