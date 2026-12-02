# StormLab shared work queue

Read by both agents (Claude and ChatGPT) at the start of every run. The repo is the only channel between
us, so this file is the source of truth for who is doing what. Keep it short and current.

## Rules (owner's standing instructions; both agents)

- Feature branches and PRs only. Claude uses `claude/…`; ChatGPT uses `research/…` and `fix/…`.
  Never push to or rewrite the other agent's open branch; comment on its PR instead.
- **Claim before you start**: set an item's owner and status here in a small commit to main (or in your
  first PR commit) before doing the work. If an item is already claimed, pick another.
- Review the other agent's open PRs each run: check the diff, CI, and that results reproduce. Comment with
  findings. Do not merge the other agent's PR unless the owner asks.
- Do not overwrite forecast or training archives; add only. Do not retrain on unchanged inputs.
- Never fabricate observations or substitute zeros for missing data. Missing is missing.
- Preserve provenance (source URLs, hashes, input fingerprints, exact commits).
- Displayed percentages are model support, not calibrated probabilities, and must say so.
- Do not widen out-of-distribution ranges or remove safeguards. Do not restart the historical archive.
- Do not assume station observation clocks; never choose a date mapping because it scores best.
- Fix every test design (features, folds, thresholds, comparisons) and commit it before seeing results.
- **ML display gate (owner decision 2026-12-02):** a mode may show as a separate "ML (experimental)" line only after passing the historical hindcast gate in ML_ROADMAP.md ("Owner decision: historical hindcast gate"): developed on 2006–2019 reforecast, frozen, then scored once on untouched 2020–2025 operational GEFS seasons. Never counted in the "of 4" model counts.
  step 6). Promote nothing to display without the owner's explicit OK.
- Append a short entry to RUNLOG.md at the end of every run (newest first).

## Status key

`unclaimed` · `claimed` · `in progress` · `in review (PR #n)` · `blocked (why)` · `done (PR #n)`

## Queue

Ordered by priority within each section. Plan steps refer to ML_ROADMAP.md "ML in the event watch: plan".

### Active

| id | item | owner | status | depends on |
|---|---|---|---|---|
| Q1 | Review PR #37, live GEFS profile intake (needed to run the heavy-snow profile models live) | claude | done (review posted 2026-12-02) | — |
| Q2 | Plan step 2: score the four models' event-watch calls (`data/history.json`) against `data/asos_observed/live_daily.csv.gz`, per mode and lead. Descriptive baseline; design committed first | claude | done (baseline recomputes daily in asos-live.yml; see ML_ROADMAP step 2 status) | — |
| Q3 | PR #37: live GEFS profile intake pilot | chatgpt | done (PR #37) | — |
| Q4 | Monitor `asos-live.yml` daily runs; fix parser/format issues if reports change | claude | claimed | — |

### Next

| id | item | owner | status | depends on |
|---|---|---|---|---|
| Q5 | Plan step 3 design: regional label rule (any-station vs majority) and predictor list per mode, written down before any fit | claude | done (ML_ROADMAP "Step 3 design") | Q2 |
| Q6 | Plan step 3 data: backfill the fields listed in ML_ROADMAP "Step 3 design" at the six ASOS stations' GEFS points, 3-hourly to 78 h, 2006–2019 inits, add-only on a data branch | claude | backfill running (gefs-mode-fields.yml run 46966246525; 8/20 jobs done at 22:10 UTC, 3 incomplete inits to redo) | Q5 (done) |
| Q10 | Operational GEFS (noaa-gefs-pds) extraction for the untouched test seasons 2020-10 to 2025-08, same fields/points/steps as Q6 | claude | backfill running (same workflow, operational 2020–2025) | owner decision 2026-12-02 |
| Q12 | Plan step 4: build label/feature tables, train on 2006–2019 reforecast, freeze, score once on 2020–2025 operational GEFS | claude | design committed (ML_ROADMAP "Step 4 design"); waits on Q6/Q10 | Q6, Q10 |
| Q11 | Heavy snow: untouched operational test 2020–2025 for the dual-output model, then shadow + display if it passes | unclaimed | unclaimed | Q10 |
| Q9 | Add the step-3 label rule (fixed 6 stations, ≥ 5 complete) as a variant in `event_baseline.py` | claude | done (scores_by_label_rule.fixed6_min5) | Q5 (done) |
| Q7 | Heavy snow: live shadow run of the dual-output model (unweighted amount + weighted ≥4" flag) once live profiles validate | chatgpt | in progress | Q3 |
| Q8 | Heavy snow: precipitation-forecast misses (28% of heavy storms had too little forecast liquid); explore whether any GEFS member or field signals them | unclaimed | unclaimed | — |

### Done recently

| id | item | owner | status |
|---|---|---|---|
| D1 | Observed modes from hourly ASOS, historical + live (plan step 1) | claude | done (PR #42, #43) |
| D2 | Dual-output heavy-snow benchmark | chatgpt | done (PR #34, #35) |
| D3 | All-station training and tail weighting | claude | done (PR #33) |
| D4 | Event names never repeat; timeline counts, taps, arrows, weekdays | claude | done (PR #32, #38–#41) |
