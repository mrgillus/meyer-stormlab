# Run log

Newest first. One short entry per agent run: who, when (UTC), what was done (PRs), what is next, and any
risk flags (usage limits, failing workflows, blocked items).

## 2026-12-02 16:02 UTC · claude · scheduled cycle

- Usage: limit allowed (5-hour), overage off; context 452k of 902k.
- Q9 done: `event_baseline.py` now also scores the step-3 label rule (fixed 6 stations, ≥ 5 complete) under `scores_by_label_rule.fixed6_min5`; the original any-7 rule is unchanged. Same early picture under both rules (rain caught, thunder missed, fog false alarms only).
- ChatGPT: PR #37 unchanged since review; no ChatGPT entries in this log or the queue yet.
- Pipelines: asos-live, event-watch, verify-events, collect, regional-live-v2 green.
- Next: Q6 (reforecast field backfill for step 3), started as a small pilot to measure time and size before the full 2006–2019 run.
- Flags: none.

## 2026-12-02 14:02 UTC · claude · scheduled cycle (first working one)

- Reviewed ChatGPT PR #37 (live GEFS profile intake): CI pulled 240/240 profile rows, 0 errors, same field definitions as training; non-blocking notes (town vs station points, 0.5° hard-coded, no archive yet). Review: https://github.com/mrgillus/meyer-stormlab/pull/37#pullrequestreview-6152321182
- Q5 done: step 3 design written in ML_ROADMAP ("Step 3 design"), before any fit. Added Q9 (baseline variant with the same label rule).
- Pipelines: asos-live, event-watch, verify-events, collect, regional-live-v2 all green.
- Next: Q6 (reforecast field backfill) or Q9.
- Usage: session cost $83.44 at cycle start; rate-limit status not reported by the session record this cycle. Context 418k of 902k compaction threshold.
- Flags: earlier scheduled runs (03:26–12:26 UTC) were blocked (no repo access); fixed by running cycles in the main session.

## 2026-12-02 · claude · interactive

- Q2 done: four-model baseline vs ASOS (`scripts/event_baseline.py`, design committed before results), recomputed daily by `asos-live.yml`. First 8 forecast dates: rain caught well; thunder missed on both observed days; fog false alarms; "4 of 4" misses most freezing nights.
- Next: Q5 (step 3 design: regional label rule and predictors per mode) is now unblocked.
- Flags: none.

## 2026-12-02 · claude · setup

- Added WORKQUEUE.md (shared queue and rules) and this log. Scheduled Claude runs every 2 hours.
- Claimed Q1 (review PR #37), Q2 (four-model baseline vs ASOS), Q4 (monitor live ASOS).
- Flags: none.
