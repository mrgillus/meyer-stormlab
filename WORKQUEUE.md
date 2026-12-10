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
| Q6 | Plan step 3 data: backfill the fields listed in ML_ROADMAP "Step 3 design" at the six ASOS stations' GEFS points, 3-hourly to 78 h, 2006–2019 inits, add-only on a data branch | claude | done: 4,860/4,870 reforecast inits complete (10 missing upstream, excluded) | Q5 (done) |
| Q10 | Operational GEFS (noaa-gefs-pds) extraction for the untouched test seasons 2020-10 to 2025-08, same fields/points/steps as Q6 | claude | done: 1,787/1,789 operational inits complete (2 missing upstream, excluded); test table not built until models are frozen | owner decision 2026-12-02 |
| Q12 | Plan step 4: build label/feature tables, train on 2006–2019 reforecast, freeze, score once on 2020–2025 operational GEFS | claude | done: rerun after valid-day fix, 9 of 11 pass; precipitation ≥1.25" and heat fail (ML_ROADMAP "Step 4 result, rerun") | Q6, Q10 |
| Q13 | Live ML shadow: run gefs_mode_fields + event_ml_tables + frozen models on each new 00Z operational GEFS cycle, archive per-day yes/no beside the four models (not displayed); display of passing modes only on owner OK | claude | live: shadow twice daily; the 9 gate-passing modes shown as "ML (experimental)" in the event timeline (owner OK 2026-12-02) | Q12 |
| Q14 | Observed-archive QC: one routine report per hour, invalid hourly precip (>4"), PNO days missing; rebuild daily labels and count label changes (ML_ROADMAP "Observed-archive QC") | claude | done: archive rebuilt; label changes in ML_ROADMAP "Q14 result"; heavy-precip retest done, narrow pass on third look (ML_ROADMAP "Heavy-precipitation retest on Q14 labels: result"); shown on the page since the 20261204 init (owner OK 2026-12-04) | — |
| Q15 | Short-range models (HRRR, RRFS): collected each snapshot under short_range, shown as an "SR n/2" pill (never in the n/4 count); score them against ASOS once enough days accrue, then decide on weighting | claude | in progress: collection + display done; scoring design committed (ML_ROADMAP "Q15 short-range scoring design"); scorer scripts/short_range_score.py archives calls each cycle, first look after 30 days and 10 event days per mode; audit 2026-12-05: 0 days scored is expected (HRRR/RRFS calls start Dec 3; Dec 3 has 4 of 6 stations complete, needs 5; Dec 4 labels arrive with the next asos-live run); first scored day Dec 3 (confirmed 2026-12-05); labels lag ~2 days (KALN, KBLV complete late) | — |
| Q16 | Per-model snow hindcast: which of GFS, ECMWF, GEM, ICON forecasts St. Louis-area snow best at 1/3/5 days (owner request 2026-12-09) | claude | paused until spring 2027: design committed; step 1 availability done (ML_ROADMAP "Q16 step 1": common period 2024-03..2026-03, ECMWF has no archived snowfall so all four use precip+temperature at 10:1); scored once 2026-12-10: only 5 observed ≥ 1" storms (< 10), "not enough storms", no ranking (ML_ROADMAP "Q16 result"); revisit after this winter as a new dated score | — |
| Q11 | Heavy snow: untouched operational test 2020–2025 for the dual-output model, then shadow + display if it passes | claude | done: PASSED the untouched 2020–2025 test, scored once (ML_ROADMAP "Q11 step (f)", PR #184); next is the Q7 live shadow, not displayed | Q10, Q7 freeze |
| Q9 | Add the step-3 label rule (fixed 6 stations, ≥ 5 complete) as a variant in `event_baseline.py` | claude | done (scores_by_label_rule.fixed6_min5) | Q5 (done) |
| Q7 | Heavy snow: live shadow run of the dual-output model (unweighted amount + weighted ≥4" flag) once live profiles validate | claude (taken over 2026-12-09; ChatGPT paused by the owner) | live shadow running daily from 2026-12-10 (ML_ROADMAP "Q7 step (b)/(c)", archived, never displayed); next: score after the season. freeze publication merged (PR #109, owner request); frozen v1 archived 2026-12-09 (PR #172, heads SHA-256 b3237dac…); live shadow waits on Q11 | Q3 |
| Q8 | Heavy snow: precipitation-forecast misses (28% of heavy storms had too little forecast liquid); explore whether any GEFS member or field signals them | claude | done: max member does not help (same CSI, twice the false alarms); misses look like dry high-ratio storms (ML_ROADMAP "Q8 result") | — |

### Done recently

| id | item | owner | status |
|---|---|---|---|
| D1 | Observed modes from hourly ASOS, historical + live (plan step 1) | claude | done (PR #42, #43) |
| D2 | Dual-output heavy-snow benchmark | chatgpt | done (PR #34, #35) |
| D3 | All-station training and tail weighting | claude | done (PR #33) |
| D4 | Event names never repeat; timeline counts, taps, arrows, weekdays | claude | done (PR #32, #38–#41) |
| D5 | Event groups capped at 5 days, stable names (Iris restored); ribbon and hour-by-hour colors match their codes | claude | done (PR #93, #95–#97) |
| D6 | AI analysis per forecast/ML update (Claude on the owner's subscription; one overall % labeled as judgment, owner choice); announcer voice, animated weather | claude | live (PR #98, #99, #102–#104, #106) |
| D7 | One wet-weather mode with intensity levels (drizzle < rain < heavy rain < thunderstorms); continuous hour axis | claude | done (PR #104, #105) |
| D8 | Drizzle alone no longer forms an event; snarkier, model-free announcer (prompt v6); canvas weather scene scaled by the called wet level; drizzle links neighbouring wet groups (owner 2026-12-05) | claude | done (PR #108, #110, #113) |
| D9 | "Beyond the Horizon": hourly board of notable U.S. weather elsewhere (SPC reports/outlooks, NWS alerts, IEM LSRs, WPC, NHC); counts from products, Claude writes narrative, sober tone for casualties (owner 2026-12-06). Social: Bluesky meteorologist list (config/bluesky_meteorologists.json), shown as unverified commentary (owner 2026-12-07). | claude | done (PR #134, #135) |
| D10 | Local event text: hourly ASOS "so far" observations in the analysis digest, hourly re-runs during active events, age stamp on page (owner 2026-12-06) | claude | done (owner OK 2026-12-06) |
| D11 | NWS product watcher: LSX alerts at the 8 page towns, WSW/SPS/HWO/AFD (AFD only if wintry), DSS briefing PDF; archived add-only on archive/nws-products; pushed to the owner's phone via ntfy within ~5-15 min (owner 2026-12-10). Use as a projection input only after an archive and an untouched test. | claude | live (archive); pushes start once the owner adds the NTFY_TOPIC secret | — |
