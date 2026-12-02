# Run log

Newest first. One short entry per agent run: who, when (UTC), what was done (PRs), what is next, and any
risk flags (usage limits, failing workflows, blocked items).

## 2026-12-02 · claude · interactive

- Q2 done: four-model baseline vs ASOS (`scripts/event_baseline.py`, design committed before results), recomputed daily by `asos-live.yml`. First 8 forecast dates: rain caught well; thunder missed on both observed days; fog false alarms; "4 of 4" misses most freezing nights.
- Next: Q5 (step 3 design: regional label rule and predictors per mode) is now unblocked.
- Flags: none.

## 2026-12-02 · claude · setup

- Added WORKQUEUE.md (shared queue and rules) and this log. Scheduled Claude runs every 2 hours.
- Claimed Q1 (review PR #37), Q2 (four-model baseline vs ASOS), Q4 (monitor live ASOS).
- Flags: none.
