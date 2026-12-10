# StormLab ML operational readiness

Keep live deterministic guidance distinct from research forecasts until independent verification is established.

## Current engineering sequence

1. Retrain existing GEFS models using all available archive shards. Independent scheduled trainer checks input fingerprints and skips unchanged data.
2. Evaluate fixed 48-hour windows from the same initialization, with both existing observation-date mappings. This reduces sensitivity to within-window redistribution but does not resolve reporting clocks.
3. Obtain independent, timestamped snow observations and documented accumulation intervals. Preserve sources, station/grid matching, and pre-event forecast issue times.
4. Expand atmospheric profile training and test physical/learned hybrid models on new winter seasons.
5. Archive prospective predictions for all named events, including failures, missing inputs and model-version metadata.
6. Validate probability calibration and operational skill against simple baselines on a genuinely untouched evaluation set. No automatic promotion from experimental reports.

## Scheduling

Regional training runs daily and on relevant code updates. The fixed 48-hour research benchmark runs daily and on code updates. GitHub Actions is the unattended execution layer. A successful planning job alone is not evidence of training or publication.

## Continuous shadow inference

Select a recent 00Z cycle with an eight-hour availability lag, evaluate unexpired lead-matched +24/+48/+72/+168h windows, and archive incomplete attempts as well as successful ones. Runs every six hours. Consult status.json for latest attempt and report.json for last complete run. Research only; no automatic promotion.

Shadow inference also runs when "Regional GEFS snowfall learning" completes successfully, but only if the last published status predates the current training reports (`--if-stale`). Each mapping records the SHA-256 of the exact `.joblib` artifact it used. Every out-of-range flag carries the feature name, units, live value and training bounds (`outside_training_detail`, plus a per-mapping `out_of_range_summary`). The bounds are never widened by inference code.

## Finding: +24h feature 103 out-of-range flag (2026-11-26)

Feature 103 in feature_version 1 is the 5-member ensemble standard deviation of 500 mb height at synoptic_5 (38°N, 82°W). It is a shared synoptic feature, so one exceedance flags every location.

- Training bounds at +24h: 0.51–20.05 gpm. Over all 3,915 complete archive initializations, +24h spread there has median 4.10, 99th percentile 12.79, maximum 21.0 gpm.
- 2026-11-26 00Z operational +24h: 27.38 gpm, from a genuine 0.5° `HGT 500 mb` record (members 5465–5548 gpm, c00 5503). Units and decoding match the archive (gpm). An independent re-extraction reproduced the value.
- Interpretation: a real, record-large short-range position uncertainty of the Thanksgiving trough over the Ohio Valley, not an extraction or unit error. The +24h shadow outputs for this cycle are correctly flagged as extrapolation.
- Open question: operational GEFS uses 30 perturbed members, of which p01–p04 are taken, while the reforecast had only 4. Whether p01–p04 spread is statistically comparable between the two systems has not been tested. Compare operational and reforecast spread climatology over a full winter before treating spread features as compatible.

## Event-driven storm pipelines

The matched-hour storm blend (`storm_blend.py`, hourly) and rapid-refresh shadow inference (`rapid_learning.py live`, hourly) take their window from the named-event catalog via `scripts/event_windows.py`. They no longer use hardcoded dates.

- Only non-routine winter modes (`snow`, `ice`) in the latest capture open a window, and only within 5 days. Flurries (`light_snow`), rain and freezing temperatures alone do not.
- A new window needs a fresh catalog (`status: current`). A window never starts in the past: if the event is already underway when first seen, it starts at the current hour.
- The selected window is pinned in `data/storm/window.json`. Its start never moves. Its end extends only when the same named event lengthens, capped at 120 hours. This keeps frozen elapsed-hour forecasts valid.
- With no active window, the scheduled jobs exit without touching published reports.
- The Thanksgiving window was seeded into `window.json` so its final hours carry over unchanged.

Thanksgiving-only case-study scripts still hold fixed dates by design: `regional_live.py`, `regional_precip_audit.py`, `atmospheric_profiles.py` (live mode) and `temporal_profiles.py`. They run only on manual dispatch or on edits to their own files. The duplicate live-inference step in `gefs48.yml` was removed. Live shadow inference is owned by `regional-live-v2.yml`.

## Clock-independent historical storm-total labels (2026-11-27)

`scripts/storm_total_labels.py` builds event-total snowfall labels from the 2000–2019 archive without assuming any station observation clock (`data/storm_total_labels/`).

- **Selection.** Storms are runs of 1–3 UTC days where the 5-member GEFS +24h precipitation is ≥1 mm, with ≤0.25 mm on the two days before and after. Selection is forecast-only.
- **Label.** The sum of station reports dated S-1..E+1. That covers the UTC window for any clock between 0 and 24h.
- **Sample size (defaults).** Station-events by split (train / validation / test): 568 / 326 / 577. But only **41 / 13 / 9** distinct storm windows reached ≥1" at some station, and **16 / 4 / 2** reached ≥4". The held-out sample is too small to evaluate heavy-snow skill.
- **Why it's small.** Most candidates fail for missing station reports (3,570 rejected vs 1,471 kept). Looser thresholds roughly double the counts at the cost of a larger clock-ambiguity bound; see `threshold_sensitivity`.
- **Finding.** On storms with ≥1" observed, the legacy daily mappings undercount the storm total by an average of 1.38" (`utc_end_date`) and 0.88" (`utc_end_previous_date`). They miss more than half the total in 44% and 24% of those storms. Daily-label training and evaluation systematically understate multi-day storm totals. That likely contributes to the reported heavy-snow underprediction and should be considered before tuning models against daily labels.

### Re-scoring existing models against storm totals

`scripts/storm_total_rescore.py` sums the existing daily RF/boosted predictions over each held-out storm, from one init. It compares them with the clock-independent total and with the legacy daily label each model was trained on. No model is refit (`data/storm_total_rescore/`).

Validation + test seasons: 903 station-storms, 154 windows. For ≥4" storms (27 station-storms, only 6 windows):

- The true storm total averages 7.44". Legacy daily labels capture only 4.40" (`utc_end_date`) or 5.11" (`utc_end_previous_date`).
- RF predicts 1.39" / 2.09" (19% / 28% of the true total). Boosted predicts 0.58" / 0.93". The physical 10:1 cold-precipitation reference predicts 5.19" (70%).
- So roughly half of the heavy-snow underprediction is label misalignment (2.3–3.0"). The rest (~3.0") is model shortfall even against the models' own labels, consistent with tree models not extrapolating.
- For 1–4" storms, most of the apparent error is label misalignment.
- Both tree models over-forecast non-snow storms by 0.06–0.31".

Implication: train and evaluate on storm totals, and favor physically anchored hybrids (phase × liquid × snow ratio) over pure tree regression for heavy events. Heavy-event conclusions remain tentative (6 windows).

### Station-dense GEFS extension (in progress)

`scripts/gefs_stations.py` and `.github/workflows/gefs-stations.yml` build a separate archive in `data/gefs_stations/`. Existing archives are untouched.

- **Stations:** every GHCN snowfall station within 75 mi of St. Louis with at least 400 usable 2000–2019 cold-season reports, capped at 150. The list is ranked by report count, never by snowfall amounts.
- **Fields:** 2 m and 850 mb temperature and 24 h precipitation (from exact 6 h blocks) at +24/+48/+72 h, 5 members, for every archive initialization.
- **Points are frozen** by the manifest fingerprint after a one-time `select` step.
- **Purpose:** raise the number of storms with complete station reports for clock-independent storm-total labels. Combine with leave-one-winter-out evaluation, since distinct storms, not stations, limit heavy-snow evaluation.
- **Validated locally:** a real 2011-02-01 extraction reproduced the existing archive's Lambert values exactly. One initialization takes about 11 s for all members.
- **Next, once complete:** extend `storm_total_labels.py` to read this archive, then train and evaluate storm-total models (physical baseline, hybrid, tree) with leave-one-winter-out splits.

## Storm-total models on station-dense labels (2026-11-28)

`scripts/storm_total_models.py` → `data/storm_total_models/`. Leave-one-winter-out over 19 winters,
4,431 station-storms, 342 storms (25 with a station ≥4", 8 storms with ≥6" station totals). Features
from the storm's first-day init only. Hyperparameters fixed in advance. Storm-weighted MAE (each storm
counts equally); 90% storm-bootstrap intervals for the difference from the 10:1 baseline.

| Observed | Storms | 10:1 physical MAE / ratio | Corrected (NNLS) | Tree (HistGB) |
|---|---|---|---|---|
| All | 342 | 0.74" / 2.25 | 0.44" / 0.79 | 0.50" / 1.02 |
| 1–4" | 61 | 2.06" / 1.49 | 1.47" / 0.51 | 1.26" / 0.72 |
| ≥4" | 25 | 3.49" / 0.97 | 3.88" / 0.31 | 3.96" / 0.37 |
| ≥6" | 8 | 4.46" / 0.95 | 6.22" / 0.30 | 6.80" / 0.35 |

Findings:
- Trained models cut false snow on non-snow and light storms (overall MAE −40%) and beat the
  baseline on 1–4" storms (tree −0.80", interval −1.32..−0.33).
- On heavy storms they shrink totals to ~⅓ of observed; the 10:1 baseline is unbiased in total
  (ratio 0.97) though noisy. Tree vs baseline on ≥4" storms: +0.47" (interval −0.61..+1.40), i.e.
  not better and plausibly worse. The corrected model learns ~3.7:1 because many forecast-cold storms
  produce little snow: squared-error fitting trades heavy-storm magnitude for light-storm accuracy.
- Test winters 2016–2018 hold only 2 heavy storms; every model, the baseline included, under-forecasts
  them (ratio ≤0.45). No conclusion about heavy-snow skill from the test winters alone.
- Nothing promoted. Next: a heavy-storm target that does not shrink (e.g. a forecast-conditioned
  snow-ratio model applied only where forecast cold precip is large, or quantile loss), judged on the
  same storm-weighted ≥4" metric.

## Heavy-snow regime models (2026-11-28)

`scripts/storm_total_heavy.py` → `data/storm_total_heavy/`. Same leave-one-winter-out folds and fixed
hyperparameters. Regime = forecast cold precip ≥ 0.2" water (2" at 10:1), forecast-only; 733
station-storms in 72 storms, containing 18 of the 25 storms with a station ≥4". Inside the regime,
models are fit on regime storms only; outside it the general tree is used. 0.4" shown as sensitivity.

Key correction to the previous section: the 10:1 baseline looked unbiased on heavy storms only because
it was scored on storms that *turned out* heavy. Among storms the forecast flags as heavy it
over-forecasts 2.5× (regime mean 5.6" forecast vs 2.3" observed). Heavy-snow skill has to be judged
on misses and false alarms together.

≥4" detection, storm level (storm forecast heavy if any station ≥4"):

| Model | Hits | Misses | False alarms | POD | FAR | CSI |
|---|---|---|---|---|---|---|
| 10:1 | 14 | 11 | 26 | 0.56 | 0.65 | 0.28 |
| General tree | 6 | 19 | 4 | 0.24 | 0.40 | 0.21 |
| Regime ratio | 5 | 20 | 4 | 0.20 | 0.44 | 0.17 |
| Regime tree | 4 | 21 | 2 | 0.16 | 0.33 | 0.15 |

- Fitting on heavy setups does not stop the shrinkage. In the regime the average outcome really is
  ~2–3", so every squared-error model predicts that and rarely reaches 4".
- The research ≥4" classifier has little skill: Brier skill 0.06 against regime climatology at 0.2",
  −0.08 at 0.4", and unreliable bins (10–25% forecasts verify 37%; 25–50% verify 4%).
- Conclusion: with these predictors (station-point t2m, t850, precip; 5 members) the data cannot tell
  which heavy-looking setups deliver. The limit is information, not model form. 10:1 remains the
  best heavy-snow detector here (highest CSI), at the cost of many false alarms.
- Next, if pursued: add predictors that separate heavy outcomes from busts, i.e. snow-ratio and
  dynamics fields (850–700 hPa temperature profile, moisture/pwat, z500/mslp pattern), from the core
  29-point archive or atmospheric profiles, and re-run this same test. Nothing promoted.

## Moisture and synoptic-pattern predictors (2026-11-28)

`scripts/storm_total_profiles.py` → `data/storm_total_profiles/`. Paired test on the 29-station labels
(1,471 station-storms from 28 stations; 325 storms; 21 with a station ≥4"; 221 in the heavy regime).
Same folds and hyperparameters; only the predictors differ: base vs base + station pwat, mslp, z500,
ensemble spread, and mslp/z500 at the 10 synoptic points.

| Model | Storm ≥4" hits / misses / false alarms | CSI | ≥4" classifier Brier skill |
|---|---|---|---|
| 10:1 | 10 / 11 / 28 | 0.20 | – |
| Regime tree, base | 8 / 13 / 6 | 0.30 | −0.14 |
| Regime tree, extended | 3 / 18 / 6 | 0.11 | +0.03 |

- No reliable gain. Extended lowers observed-≥4" storm MAE by 0.35" (interval −0.69..+0.02, borderline)
  but detects fewer heavy storms; overall MAE unchanged (+0.02", interval −0.02..+0.07).
- The classifier stays near zero skill with or without the new fields.
- With 21 heavy storms and ~30 extra predictors this test can only detect a large effect; none is
  present. The fields that most plausibly separate heavy snow from busts (700 hPa temperature and
  moisture, 700 hPa lift, 925 hPa temperature) are not in the historical archive; the atmospheric
  profile pilot completed only 4 of 12 tasks. Testing them needs a profile backfill at the station
  points (GEFSv12 reforecast tmp/spfh/vvel pressure files). Nothing promoted.

## Station profile backfill (started 2026-11-28)

`scripts/gefs_station_profiles.py` + `.github/workflows/gefs-station-profiles.yml` →
`data/gefs_station_profiles/`. At the same 141 points as `data/gefs_stations` (parent fingerprint
recorded): t925, t800, t700, t600, q700, w850, w700 (omega) and pwat, five members, every 12 h to +72 h
(two values per storm day). About 25 s per initialization; ~600 per run. When complete: remove the
schedule, then rerun the heavy-snow test (`storm_total_heavy` metrics) with these predictors added.

Completed 2026-11-29: 3,919 / 3,925 inits complete; 6 lack one member's source file on NOAA S3 (404)
and stay incomplete. Schedule removed (manual dispatch only).

## Vertical-profile heavy-snow test (2026-11-29)

`scripts/storm_total_vertical.py` → `data/storm_total_vertical/`. Paired leave-one-winter-out on all 4,431
station-events (141 stations, 342 storms, 25 with a station ≥ 4"), base 13 features vs base + 10 profile
features (warm layer aloft, precip-weighted t925/t700/t600, q700, min omega 700/850, pwat), fixed before
any result was seen. Same folds, hyperparameters, regime (cold precip ≥ 5.08 mm) and station-events.

| model | storm ≥4" hits / misses / false alarms | CSI | regime storm-wtd MAE | all storm-wtd MAE |
|---|---|---|---|---|
| 10:1 | 14 / 11 / 26 | 0.28 | 3.39 (2.5× too high) | 0.74 |
| regime tree, base | 4 / 21 / 2 | 0.15 | 1.55 | 0.50 |
| regime tree, + profiles | 8 / 17 / 3 | 0.29 | 1.38 | 0.45 |
| general tree, + profiles | 6 / 19 / 2 | 0.22 | 1.26 | 0.43 |

- Profiles minus base, storm-weighted MAE on observed ≥ 4": tree −0.62" (90% −1.00..−0.25), regime tree
  −0.59" (−1.02..−0.13); all storms −0.07 / −0.05, both intervals below zero. 1–4" storms: no clear change.
- In-regime P(≥4") classifier: Brier skill vs climatology 0.06 → 0.36; storm-bootstrap Brier difference
  −0.051 (90% −0.112..+0.002, just touching zero). Forecasts of 25–75% verified at 60–64%, 75%+ at 89%
  (n = 18): somewhat under-confident in the middle, so not usable as displayed probability without calibration.
- First predictor change that clearly helps heavy storms: the profile model matches 10:1's CSI with 3 false
  alarms instead of 26, but still misses 17 of 25 heavy storms. Sample is 25 heavy storms; research only,
  nothing promoted. Next candidates: calibrate the classifier on held-out winters; test lead-time robustness
  (init S−1) before any live use, which would also need profile fields extracted from live GEFS.

## Vertical-profile checks: calibration and one-day-earlier init (2026-11-29)

`scripts/storm_total_vertical_checks.py` → `data/storm_total_vertical_checks/`. Outcome: **not ready for
live use; live profile extraction not started.**

- Calibration (Platt scaling fit only on inner leave-one-winter-out predictions from training winters,
  method chosen in advance): made the P(≥4") classifier worse. Brier skill 0.36 → 0.28; calibrated minus raw
  Brier +0.014 (90% +0.000..+0.028). Calibrated 50–75% forecasts verified 35%, 75%+ verified 63%. The
  raw out-of-fold forecasts were already about as reliable as this sample allows; what calibration exposes
  is that the classifier's behaviour shifts between folds.
- Instability: refitting on storms of 1–2 days only (89% of station-events, 23 of 25 heavy storms) at the
  same init cut Brier skill to 0.11 and regime-tree CSI to 0.21. The 0.36 headline leans on a few storms
  (the 3 multi-day heavy storms score 0.56 alone), so it should not be quoted as a stable skill level.
- One day earlier (same 3,954 station-events, 307 storms, 23 heavy), init S vs init S−1:

  | model | storm ≥4" CSI, S | CSI, S−1 | obs ≥4" storm-wtd MAE, S | S−1 |
  |---|---|---|---|---|
  | 10:1 | 0.27 (12/11/21) | 0.24 (10/13/19) | 3.23 | 2.77 |
  | regime tree, base | 0.13 | 0.08 | 4.13 | 4.28 |
  | regime tree, + profiles | 0.21 | 0.12 | 3.92 | 3.90 |

  Profiles still reduce heavy-storm error vs base at both inits (S: −0.21", 90% −0.55..+0.13; S−1:
  −0.38", −0.74..−0.05), but P(≥4") Brier skill falls to about zero a day out (raw −0.01, calibrated 0.05).
- Takeaway: the profile fields carry real signal for heavy-storm amounts, but with ~25 heavy storms the
  ≥4" probability is neither stable nor calibratable, and all trained models still miss most heavy storms
  that 10:1 catches (at the cost of many false alarms). More heavy-storm cases (more stations, or a longer
  label record) matter more now than further model work. Nothing promoted.

## More heavy-storm cases: 75–150 mi station ring (started 2026-11-29)

Where heavy storms are lost (75 mi stations, GHCN): 82 distinct storms have a ≥ 4" daily report, but only
~25 reach the labels. Per storm, best outcome: labeled 23, forecast dry ring not dry 38, incomplete reports 9,
forecast dry/missing 5, outside train/validation/test seasons 4 (Jan–Mar 2000, Nov–Dec 2019), longer than
3 days 2, no init 1. The dry ring is the clock-independence safeguard, so it stays; the season edge is a
free +2 storms (Nov 11 and Dec 14–15 2019) to include in the next label build.

Distinct storms with a ≥ 4" report by radius (stations with ≥ 400 usable cold-season reports): 75 mi 82,
100 mi 100, 125 mi 123, 150 mi 147, 200 mi 179. 150 mi chosen: ~1.8× the storms for ~2.6× the points.

`scripts/gefs_stations_wide.py` + `.github/workflows/gefs-stations-wide.yml`: 399 GHCN stations (75–150 mi,
same quality rules, GHCN-Daily via its AWS mirror) on 224 GEFS grid points (stations sharing a nearest
gridpoint in all 8 source grids share a point; grouping read from real GRIB messages). Each shard holds the
core (t2m/t850/precip24 +24/48/72 h) and profile fields, using the existing modules' extract/validate code.
~41 s and ~100 KB per init (~400 MB total), so shards and progress.json are committed to the data branch
`archive/gefs-stations-wide`; manifest, station list and observations stay on main. When complete: remove
the schedule, build labels for the ring (same storm_total_labels rules), and rerun storm_total_vertical and
the checks on 75 mi + ring.

## More heavy-storm cases: results (2026-11-30)

Backfill finished 2026-11-30: 3,916 of 3,925 inits complete, 9 exhausted (no data after retries, left
out, not filled); schedule removed. `scripts/storm_total_ring.py` → `data/storm_total_ring/` (labels,
combined out-of-fold predictions, report.json). Same label rules, features, folds, hyperparameters,
regime and storm clustering as the vertical test, plus the two edge winters (Jan–Mar 2000, Oct–Dec 2019,
split "edge"), included by a decision made before any result was seen. 75 mi labels without the edge
winters reproduce `data/storm_total_labels_stations` exactly (4,431 rows).

| scope | station-events | storms | storms with a station ≥4" |
|---|---|---|---|
| 75 mi (141 stations) | 4,736 | 360 | 27 |
| 75–150 mi ring (399 stations) | 15,337 | 593 | 69 |
| both (540 stations) | 20,073 | 604 | 78 |

The ring sees mostly the same weather systems as the 75 mi stations (604 storms in both vs 593 in the
ring), so it is an independent replication on new stations, not on new storms. But 51 of its 69 heavy
storms had no ≥4" report within 75 mi, so it roughly triples the heavy cases.

Storm ≥4" contingency (hits / misses / false alarms, CSI):

| model | 75 mi | ring | both |
|---|---|---|---|
| 10:1 | 16/11/28, 0.29 | 44/25/47, 0.38 | 50/28/46, 0.40 |
| regime tree, base | 5/22/2, 0.17 | 22/47/10, 0.28 | 22/56/7, 0.26 |
| regime tree, + profiles | 9/18/4, 0.29 | 29/40/7, 0.38 | 31/47/6, 0.37 |

- **Profile benefit replicates on the ring.** Profiles minus base, storm-weighted MAE on observed ≥4"
  storms (90% storm bootstrap): regime tree 75 mi −0.42" (−0.81..−0.02), ring −0.33" (−0.51..−0.15),
  both −0.28" (−0.48..−0.08); general tree ring −0.24" (−0.42..−0.04). Smaller than the 75 mi estimate but
  with intervals well clear of zero. All storms: about −0.05" in every scope. 1–4" storms: ring −0.11"
  (−0.19..−0.04), 75 mi and combined not clear.
- On the ring the profile regime tree matches 10:1's CSI (0.38) with 7 false alarms instead of 47, but
  still misses 40 of 69 heavy storms that 10:1 catches 44 of.
- In-regime P(≥4") Brier skill vs climatology, base → profiles: 75 mi 0.03 → 0.39, ring 0.22 → 0.30, both
  0.26 → 0.33. Platt calibration again hurts at 75 mi (calibrated minus raw Brier +0.008, 90%
  +0.001..+0.015) and is neutral on the ring and combined (intervals span zero). Calibration is not needed
  at this sample size; the raw out-of-fold numbers are research output only, never displayed.
- **One day earlier** (storms of 1–2 days, same station-events at both inits): on the ring, profiles still
  beat base on heavy storms at S (−0.34", −0.58..−0.10) and S−1 (−0.29", −0.49..−0.06), and P(≥4") Brier
  skill holds (raw 0.22 at S, 0.24 at S−1). At 75 mi skill a day out was ~0 before and is still weak
  (0.02 raw). So the earlier "falls to zero a day out" result looks like a small-sample artefact.
- Takeaway: with ~3× the heavy cases, the profile fields still help heavy-storm amounts, a day ahead
  too, and the ≥4" classifier is steadier. Trees still under-forecast: they miss more than half of heavy
  storms that a plain 10:1 ratio catches. Research only; nothing promoted. Next candidates (not started):
  train on the combined set and score the 75 mi stations, and address heavy-storm under-prediction
  (e.g. quantile or tail-weighted loss), before any live profile extraction.

## Training on all stations, and tail weighting (2026-11-30)

`scripts/storm_total_transfer.py` → `data/storm_total_ring/transfer_report.json`. Design committed before
running (a1f8bfae): score the 75 mi station-events with the regime tree (base + profile features, same
folds and hyperparameters) trained on (1) 75 mi rows only, (2) all 540 stations, (3) all stations with
training weight 1 + observed inches. Arm 1 reproduces the earlier 75 mi result exactly (3.64", 9/18/4).

Scored at the 75 mi stations (360 storms, 27 with a station ≥ 4"):

| model | storm ≥4" hits/misses/false alarms | CSI | storm-wtd MAE all | ≥4" | ≥4" pred/truth |
|---|---|---|---|---|---|
| 10:1 | 16/11/28 | 0.29 | 0.73 | 3.41 | 0.97 |
| trained on 75 mi | 9/18/4 | 0.29 | 0.43 | 3.64 | 0.52 |
| trained on all stations | 10/17/5 | 0.31 | 0.37 | 3.21 | 0.68 |
| all stations, weighted | 14/13/5 | 0.44 | 0.45 | 2.68 | 0.72 |

- **More stations help the 75 mi forecasts**: all-stations minus 75-mi-only, heavy storms −0.43" (90%
  −0.63..−0.24), all storms −0.06" (−0.09..−0.04), 1–4" no change. No downside seen.
- **Tail weighting trades ordinary-storm accuracy for heavy-storm skill**: weighted minus unweighted,
  heavy storms −0.53" (−0.72..−0.33) and CSI 0.31 → 0.44, beating 10:1's 0.29 with 5 false alarms instead
  of 28; but all storms +0.08" (+0.06..+0.10) worse, overall forecast/observed 1.01 → 1.34 (small storms
  over-forecast). Scored on all 540 stations the pattern is the same: heavy −0.38" (−0.50..−0.26), CSI
  0.37 → 0.46 vs 10:1 0.40 (11 vs 46 false alarms), all storms +0.10" worse.
- Takeaway: train on all stations (clear win). Tail weighting is a heavy-storm tool, not a general
  improvement; it should not replace the unweighted amount forecast. A candidate worth testing next is using
  the weighted model only for the ≥4" flag while keeping the unweighted model for amounts. Still misses
  about half of heavy storms. Research only; nothing promoted.

## Where heavy storms are lost (2026-11-30)

`scripts/storm_total_miss_diagnostic.py` (descriptive, no fitting, from the combined ring predictions).
For each of the 78 storms with a station ≥ 4", the largest forecast cold liquid × 10 over its heavy stations:

| forecast liquid × 10 | storms | caught by regime tree + profiles | median max observed |
|---|---|---|---|
| < 2" | 14 | 0 | 4.5" |
| 2–3" | 8 | 0 | 5.0" |
| 3–4" | 15 | 3 | 5.2" |
| ≥ 4" | 41 | 23 | 6.7" |

- 22 of 78 heavy storms (28%) had GEFS ensemble-mean cold liquid below 3" at 10:1 at every heavy station:
  precipitation-forecast misses that no snow-ratio model on these inputs can catch.
- The room for model work is the 41 storms where forecast liquid already supported ≥ 4" (the unweighted
  tree catches 23) and the 15 near-misses at 3–4".
- PR #34/#35 (ChatGPT): the dual output (unweighted all-station amount + weighted ≥4" flag) reproduced in
  CI digit for digit; see the review on #35.

## ML in the event watch: plan (2026-12-02)

Goal: ML forecasts for every event-watch mode, archived next to the four deterministic models (GFS, ECMWF,
GEM, ICON) and shown on the page only after they verify on data the models never saw. Until then ML stays
off the page (owner decision 2026-12-02).

1. **Clock-exact observed modes.** NOAA Integrated Surface Database hourly reports (AWS mirror
   `noaa-global-hourly-pds`, timestamped UTC) for the 7 ASOS stations in the event-watch box: KSTL, KSUS,
   KBLV (back to 1973/1938), KSET, KALN, KCPS (2006–), KFYG (2012–). Daily labels per Central-time day using
   the event-watch definitions (rain ≥ 0.25", precipitation ≥ 1.25", gust ≥ 45 mph, thunder, fog, drizzle,
   freezing precipitation, snow reported, daily max/min temperature). Hourly timestamps remove the
   observation-clock problem for these modes. Accumulating snow (≥ 2") stays on GHCN event totals: ISD
   has no reliable snowfall.
2. **Baseline.** Score the four models' event-watch calls (`data/history.json` captures) against step 1,
   per mode and lead. This is what ML has to beat.
3. **Training data.** GEFS reforecast predictors per mode at the station points, adding fields the current
   archive lacks (10 m wind and gust, CAPE/lifted index for thunder, near-surface humidity for fog),
   backfilled like the profile fields. Labels from step 1, 2000–2019.
4. **Models.** One per mode, leave-one-season-out, fixed before results are seen, scored with the same
   contingency and storm/event clustering as the snow work, plus a simple-baseline comparison.
5. **Shadow.** Live inference per mode on each new GEFS cycle; each event day archives ML yes/no next to the
   four models' votes. Not displayed.
6. **Gate.** Prospective verification on an untouched period (at least one full cool season for winter
   modes, one warm season for thunder/heat): ML must match or beat the four-model consensus on
   contingency skill before it is shown as a fifth, labeled column.

### Step 1 status: observed modes archive (2026-12-02)

`scripts/asos_observed.py` → `data/asos_observed/daily.csv.gz` (49,154 station-days) + `manifest.json`
(every source file with size and SHA-256; missing station-years recorded, never filled).

- Check against GHCN for KSTL 2024: annual precip 50.84" in both, daily correlation 0.997, ≥ 0.25" days agree
  on 99.7% of days, daily max/min within ~1 °F (90th percentile).
- Complete days start 2005 at KSTL/KSUS (earlier ISD files carry no raw METAR text, which the single parser
  needs), 2005 at KBLV, 2006 at KSET/KALN/KCPS, 2012 at KFYG; all end Aug 2025 (end of the AWS mirror).
  Overlap with the 2000–2019 GEFS reforecast is therefore 2005–2019.
- KSTL per year: rain ≥ 0.25" 41 days, ≥ 1.25" 7.5, gust ≥ 45 mph 7.7, thunder 51, fog 13, drizzle 32,
  freezing precip 5.6, snow reported 32. Counting a day if any of the 7 stations reports it roughly doubles
  most counts (fog 85, drizzle 119), like the event watch's any-place regional rule; how to define the
  regional label for training is a step-3 decision, to be fixed before any model is fit.
- Live: `scripts/asos_live.py` + `.github/workflows/asos-live.yml` (daily) pull raw METARs for the same 7
  stations from the Iowa Environmental Mesonet, keep them in monthly files (`live_metar/`, add-only) and
  recompute `live_daily.csv.gz` with the same parser. This is the ground truth for step 2.

### Step 2 status: four-model baseline (2026-12-02)

`scripts/event_baseline.py` → `data/event_baseline/report.json`, design committed first (9224f3ff), recomputed
daily by `asos-live.yml` after each fetch. Per mode and lead bucket: each model's calls and "at least k of 4
models" (the page's counts) against the 7-station observed region-day.

First run: 8 forecast dates (Nov 24 – Dec 1), so these are anecdotes, not skill:
- Rain ≥ 0.25": every observed rain day caught at 0–3 days, no false alarms.
- Thunder: observed on 2 days (around Nov 29) at short lead; no model flagged either.
- Fog: model-flagged days with no fog reported at any station (false alarms only).
- Freeze: "at least 1 of 4" catches nearly all freezing nights; "4 of 4" misses most (CSI 0.39 at 0–1 days,
  0.14 at 4–7), because models disagree near 32 °F.
- No observed gusts ≥ 45 mph, freezing rain, ≤ 10 °F or ≥ 100 °F days yet; those rows are empty.
Read with the event counts (n per row); samples grow by one forecast date per day.

### Step 3 design (fixed 2026-12-02, before any fit or label/feature tabulation)

**Label (all modes).** One regional label per Central-time day, over a fixed station set so the base rate
does not drift as stations are added: KSTL, KSUS, KBLV, KSET, KALN, KCPS (KFYG starts 2012 and is left out).
A day is used only if at least 5 of the 6 have complete records; the label is "observed at any complete
station" (the analogue of the event watch's any-place rule). Training seasons 2006–2019 (Sep–Aug seasons,
all six stations exist; GEFSv12 reforecast ends 2019). Per-station labels are kept for diagnostics only.
The step-2 baseline gets this same 6-station ≥ 5 rule as an added variant, so the step-6 gate compares ML
and the four models on one label definition.

**Forecast window.** GEFSv12 reforecast 00Z inits, 5 members (c00, p01–p04, as the existing archive). A
Central-time day D is 06Z D to 06Z D+1 (CST; the CDT hour offset is ignored and recorded as a limitation),
built from 3-hourly accumulations and 3/6-hourly instantaneous fields, so forecast and observed days align
exactly. Day 1 = valid day after the init date (lead 06–30 h), day 2, day 3 (to 78 h). One model per mode with
lead day as a feature.

**Points.** The GEFS grid points nearest the six stations (0.25° where the field exists, else 0.5°,
recorded per field). Regional features are the max (or min, for "low" fields) over the six points of the
ensemble mean, plus ensemble spread and the count of members crossing the event-watch threshold where one
exists.

**Fields to backfill (Q6; all confirmed present in the reforecast listing):** apcp_sfc, tmp_2m, tmax_2m,
tmin_2m, spfh_2m, ugrd_hgt/vgrd_hgt (10 m), gust_sfc, pres_msl, cape_sfc, cin_sfc, hlcy_hgt, tcdc_eatm,
hgt_ceiling, pbl_hgt, pwat_eatm, plus tmp_pres / ugrd_pres / vgrd_pres at 925/850/500 mb. No precipitation-
type or visibility fields exist; freezing rain and snow use the temperature profile with precipitation (as
the heavy-snow work), fog uses humidity, wind, ceiling and boundary-layer depth.

**Predictors per mode** (every mode also gets day-of-year sin/cos and lead day):
- rain, precipitation, drizzle: precip mean/max-member/members ≥ threshold, pwat, 2 m and 850 mb temperature,
  min MSLP, cloud cover.
- thunderstorm: max CAPE, min CIN, helicity, precip, pwat, 10 m–500 mb wind difference (shear).
- wind: max gust, max 10 m and 850 mb wind, MSLP range across the points.
- fog: min dew-point depression (from spfh_2m and tmp_2m), min 10 m wind, min ceiling, min PBL height,
  previous-day precip, cloud cover.
- ice, light snow: 2 m / 925 / 850 mb temperature (min, max, warm-layer flag), precip.
- freeze, cold, heat: tmin_2m / tmax_2m mean, spread, member extremes.

**Model and scoring.** HistGradientBoostingClassifier, the heavy-snow hyperparameters, leave-one-season-out.
Probabilities are scored (Brier skill vs climatology, reliability) but never displayed. The yes/no cut-off
is chosen per mode to maximize CSI on inner leave-one-season-out folds of the training seasons only. Scores:
hits/misses/false alarms, CSI, POD, FAR, bias, with season-block bootstrap 90% intervals. Baselines fitted
on the same folds: climatology, and "at least k of 5 GEFS members cross the event-watch threshold" with k
chosen the same inner-fold way. The four Open-Meteo models have no history before Nov 2026, so ML vs those
four is only measured prospectively (step 5–6).

**Not in step 3:** accumulating snow (GHCN totals; the heavy-snow work covers it), temperature anomalies and
apparent-temperature modes (need normals/humidity work), showers (no observed analogue).

### Q6 pilot: measured cost and scope amendment (2026-12-02, before any data pull or fit)

Pilot (init 2010-07-01, member c00, 16 GRIB messages at the six station points, via the existing
`regional_archive.index/decode` byte-range path): all records found; 0.45 MB and 0.87 s per message
sequential (≈ 0.1 s with the 10 workers the profile backfill used). Every message is a full global field, so
size scales with message count, not with the number of points.

The step-3 design as written (≈ 30 fields, 3-hourly to 78 h, 5 members) is ≈ 1,430 messages per init:
≈ 640 MB and ≈ 2.5 min per init, ≈ 200 h and 3.3 TB for the 2006–2019 inits. Not workable.

**Amended scope (supersedes the step-3 design where they differ):**
- Days 1–2 only (lead 06–54 h). Day 3 can be added later as a separate, pre-registered extension.
- Members c00 and p01–p04 for the core fields (precipitation and temperature: apcp 6-hour windows, tmax_2m,
  tmin_2m, 8 messages each per member); c00 and p01 only for the other 17 fields, at two times per Central
  day (18Z ≈ afternoon, 06Z next day ≈ night): cape, cin, gust, spfh_2m, tmp_2m, ugrd/vgrd 10 m, pres_msl,
  hlcy, tcdc, hgt_ceiling, pbl_hgt, pwat, tmp 850 and 925 mb, ugrd/vgrd 500 mb.
- Two times per day for instantaneous fields means CAPE, gust and similar are sampled, not daily maxima;
  recorded as a limitation. Precipitation and max/min temperature still cover the full Central day exactly.
- Per init: 5 × 24 + 2 × 68 = 256 messages ≈ 115 MB, ≈ 26 s with 10 workers. All 2006–2019 inits
  (≈ 5,100): ≈ 37 h of runtime and ≈ 590 GB of transfer from the public AWS bucket, spread over scheduled
  Actions runs like the earlier backfills, with shards on a data branch (add-only, fingerprinted).
- Ensemble-count features ("members crossing the threshold") use 5 members for precipitation and
  temperature and 2 for the rest.

## Owner decision: historical hindcast gate (2026-12-02)

The owner replaced the step-6 gate ("a full prospective season before display") with a historical hindcast
test, so ML can reach the page now and keep learning as new data arrives. Fixed before any data pull:

- **Development:** GEFSv12 reforecast inits 2006–2019, leave-one-season-out, as in the step-3 design (amended
  scope). All model choices (features, hyperparameters, CSI cut-offs) are made here only.
- **Untouched test:** operational GEFS archive (`noaa-gefs-pds`, the same system the live ML reads), 00Z inits
  2020-10-01 to 2025-08-24 (ASOS AWS mirror ends 2025-08-25), five Sep–Aug seasons. Models are refit once on
  all development seasons, frozen (artifact SHA-256 recorded), then scored once on the test seasons. No
  change after seeing test results; a failed mode stays off.
- **Pass, per mode:** test-season CSI at or above both (a) climatology and (b) the GEFS-member baseline ("at
  least k of the members cross the event-watch threshold", k from development), with the season-block
  bootstrap 90% interval of ML minus baseline CSI not entirely below zero, and at least 10 observed event
  days in the test seasons. Probabilities stay undisplayed; reliability is reported.
- **Display:** a passing mode shows as a separate "ML (experimental)" line in the event card, never counted in
  the "of 4" model counts, labelled as model output and not a calibrated probability.
- **Field notes:** operational CAPE/CIN are 180–0 mb layer values, reforecast CAPE/CIN are surface-based; the
  test seasons measure whether that matters. Ceiling height is not in the operational archive and is dropped.
- **Heavy snow:** the dual-output heavy-snow model gets the same treatment (development 2000–2019 as already
  done; untouched operational test 2020–2025 storms) before display.

## Step 4 design: tables, models, test (fixed 2026-12-02, before any table is built or model fit)

Written while the Q6/Q10 backfill (`gefs-mode-fields.yml`, run 46966246525) was still running; no shard was
opened for anything but completeness counts. This supersedes earlier sections where they differ.

**Corrections to earlier notes.** Surface-based CAPE/CIN exist in both archives with identical names
(checked against the real `.idx` files in PR #52), so the "180–0 mb layer" note in the gate section is wrong
and the test does not depend on it. Ceiling height was not extracted (absent operationally) and is dropped.

**Modes (11).** rain, precipitation, wind, thunderstorm, fog, drizzle, ice, light_snow (from
`data/asos_observed/daily.csv.gz`), and freeze (tmin ≤ 32 °F), cold (tmin ≤ 10 °F), heat (tmax ≥ 100 °F) from
the same file's station tmin/tmax. A mode with fewer than 10 observed event days in either the development or
the test seasons is reported as "too few events" and cannot pass.

**Label.** `fixed6_min5` exactly as in `event_baseline.py`: event if observed at any complete station among
KSTL, KSUS, KBLV, KSET, KALN, KCPS; the day is used only if ≥ 5 of the 6 are complete; otherwise no label
and the row is dropped (never filled).

**Rows.** One row per (init, lead day): day 1 = Central day starting 06Z on the day after init (06–30 h),
day 2 = 30–54 h. An init is used only if its shard is `complete` with the current fingerprint; incomplete
inits are excluded whole and listed in the report (none are filled or partly used).

**Seasons.** Sep–Aug by the valid day. Development: reforecast inits 2006-09-01 .. 2019-12-31, i.e. 13 full
seasons 2006/07–2018/19 plus a partial 2019/20 fold (Sep–Dec). Test: operational inits 2020-10-01 ..
2025-08-24 (partial 2020/21 from October, then four full seasons). Valid days after 2025-08-24 have no
labels and drop out.

**Features (identical code for both archives).** Per member and point, day totals/extremes first, then
regional and ensemble summaries:
- apcp: day total (sum of the four 6-hour windows). Features: ensemble mean of the max over points; max and
  min member of that; members (of 5) with max-over-points ≥ 0.01", ≥ 0.25", ≥ 1.25"; day-1 total for day-2
  rows ("previous day"; missing for day-1 rows, left as NaN, which the model handles natively).
- tmax/tmin: day max of tmax windows / day min of tmin windows. Features: ensemble mean of the regional max
  (tmax) or min (tmin), member spread (max − min), extreme member, members crossing 32 °F, 10 °F (tmin) and
  100 °F (tmax).
- Two-member fields at the day's two times (day 1: 18 and 30 h; day 2: 42 and 54 h), member mean at each
  time: max over points of cape, gust, hlcy, pwat, tcdc, hpbl, t2m, t925, t850, spfh2, 10 m wind speed,
  850 mb wind speed; min over points of cin, mslp, hpbl, 10 m wind speed, 2 m dew-point depression (from
  spfh2, t2m and mslp); MSLP range across points; 10 m–500 mb vector wind difference (max over points).
  Plus the larger of the two members' max gust, and of their max CAPE.
- Every row: day-of-year sin/cos (of the valid day), lead day (1 or 2).
All modes use the same feature set (no per-mode selection to tune on), so the step-3 per-mode lists are
superseded by this single list.

**Model.** HistGradientBoostingClassifier with the heavy-snow settings (`storm_total_heavy.CLF`: max_iter 200,
learning_rate 0.05, max_depth 3, min_samples_leaf 20, l2_regularization 1.0, random_state 0), one per mode,
unweighted. Development scoring: leave-one-season-out over the 14 development folds. Yes/no cut-off: the
probability maximizing CSI on inner leave-one-season-out predictions within the training seasons of each
outer fold (grid 0.02–0.98 step 0.01). Final model: refit on all development rows; cut-off from leave-one-
season-out over all development seasons; artifact SHA-256 and the feature list recorded before the test
shards are opened.

**Baselines (fitted the same way, same rows).**
- Climatology: the training seasons' event rate in a ±15-day window around the valid day-of-year, with its
  cut-off chosen by the same inner-fold CSI rule.
- GEFS members: "at least k members cross the threshold", k (1..members) chosen by the same inner-fold rule.
  Member thresholds: rain day total ≥ 0.25"; precipitation ≥ 1.25"; freeze/cold/heat as the labels; wind
  max gust ≥ 45 mph (2 members, sampled times). Modes without a forecast threshold get fixed physical
  proxies, written here before any look: thunderstorm CAPE ≥ 500 J/kg at either time and day total ≥ 0.04";
  fog 2 m dew-point depression ≤ 1 °C and 10 m wind ≤ 3 m/s at the same time; drizzle day total 0.01–0.10"
  with cloud ≥ 90% at both times; ice day total ≥ 0.01" with t2m ≤ 0 °C and t850 > 0 °C at the same time;
  light_snow day total ≥ 0.01" with t2m ≤ 2 °C, t925 ≤ 0 °C and t850 ≤ 0 °C at the same time. For 2-member
  conditions the members are c00 and p01, with their apcp.

**Test (once).** Score the frozen models, frozen cut-offs and frozen baselines on the test rows. Report per
mode and lead day: hits, misses, false alarms, CSI, POD, FAR, bias, Brier skill vs climatology, reliability
(10 bins), and the season-block bootstrap (2,000 resamples of test seasons, seed 0) 90% interval of ML minus
each baseline's CSI. Pass rule as in the gate section, on both lead days pooled. Results are written to
`data/event_ml/test_report.json` with the code commit and the input fingerprints; no change after reading
them, and a failing mode stays off the page.

## Step 4 result: one-time untouched test (2026-12-02)

Frozen models (PR #56, hashes in `data/event_ml/frozen/manifest.json`) scored once on operational GEFS 00Z
inits 2020-10-01 .. 2025-08-24 (1,787 complete inits, 3,574 rows; `data/event_ml/test_report.json`). The
scorer was committed before the test table was built (cf2c3742). Nothing was changed after the results.

| mode | test event days | CSI ML / climatology / GEFS members | result |
|---|---|---|---|
| rain ≥ 0.25" | 303 | .34 / .19 / .23 | pass |
| precipitation ≥ 1.25" | 93 | .17 / .08 / .09 | pass |
| wind gust ≥ 45 mph | 96 | .18 / .06 / .05 | pass |
| thunderstorm | 308 | .39 / .27 / .27 | pass |
| fog | 421 | .34 / .24 / .22 | pass |
| drizzle | 636 | .51 / .36 / .06 | pass |
| ice (freezing precip) | 29 | .16 / .06 / .16 | **fail** (below the member baseline by .001) — stays off |
| light snow | 153 | .39 / .23 / .33 | pass |
| freeze ≤ 32 °F | 549 | .79 / .66 / .65 | pass |
| cold ≤ 10 °F | 51 | .71 / .14 / .56 | pass |
| heat ≥ 100 °F | 18 | .16 / .04 / .14 | pass, with caveats: 18 event days, false-alarm ratio .84, Brier skill vs climatology −0.70 (probabilities poorly calibrated) |

Caveats for every mode: the low CSIs for precipitation and wind mean most "yes" calls are false alarms (FAR
~.72); the label is "observed at any of six stations", like the page's any-place rule; days 1–2 only.
Display remains subject to the owner's explicit OK (separate "ML (experimental)" line, never counted in
"of 4", labelled as model support, not a probability). Live inference needs the operational GEFS extraction
running per cycle (shadow first).

## Valid-day bug: step-4 results withdrawn and rerun (2026-12-02)

The step-4 tables labelled the 06–30 h window of a 00Z init on date D as Central day D+1. By the design's own
definition (Central day D = 06Z D to 06Z D+1), that window is day D. The step-4 design's line "Day 1 = valid
day after the init date (lead 06–30 h)" was itself wrong, and the code followed it. Every row's label was
therefore one day late.

It was found during the live shadow check: the rain model ignored a 1" forecast. In the development table,
forecast precipitation and KSTL observed precipitation had a rank correlation of only ~0.27 in every year
of both archives. A diagnostic at offsets −2..+2 days (operational 2021–2025, KSTL) gave rank correlations
0.20 / **0.71** / 0.27 / 0.05 / 0.01 for precipitation, and 0.91 / **0.98** / 0.91 / 0.83 / 0.80 for daily max
temperature, at offset −1, the clock-correct mapping. The fix comes from the clock definition. The offsets
only revealed the error, and no mapping was chosen by score.

**Consequences.** The dev results (PR #56), the frozen models and the "Step 4 result" test (PR #57) are
withdrawn; they stay in git history. With the one-line fix (`valid = init + (lead − 1)`) and nothing else
changed (same features, folds, model settings, cut-off rule, baselines, pass rule and code), the
development table is rebuilt, the models are refit and refrozen, and the test is rerun once.

Disclosure: the test seasons' scores were seen once, with misaligned labels, before this rerun. No design
choice is changed in response; the rerun's results replace the earlier ones as the gate result.

Also found: one station-day in `daily.csv.gz` has an implausible precipitation total (312"). It is a label
error affecting at most the "precipitation" mode that day, and it is queued for the observed-archive QC
(not changed here, so the rerun's labels are identical to the first run apart from the date fix).

### Step 4 result, rerun after the valid-day fix (2026-12-02) — replaces "Step 4 result"

Refrozen models (hashes in `data/event_ml/frozen/manifest.json`, committed before the test table was
rebuilt), scored once on the same 3,574 operational test rows (`data/event_ml/test_report.json`). With
correct dates the GEFS-member baseline is much stronger too, so the margins are tighter.

| mode | test event days | CSI ML / climatology / GEFS members | ML − members 90% | result |
|---|---|---|---|---|
| rain ≥ 0.25" | 303 | .56 / .19 / .55 | −.003 … .036 | pass (narrowly over members) |
| precipitation ≥ 1.25" | 93 | .23 / .08 / .24 | −.043 … .019 | **fail** — stays off |
| wind gust ≥ 45 mph | 96 | .26 / .06 / .09 | .098 … .249 | pass |
| thunderstorm | 308 | .50 / .27 / .45 | .019 … .087 | pass |
| fog | 421 | .33 / .24 / .19 | .113 … .175 | pass (FAR .58) |
| drizzle | 636 | .60 / .36 / .05 | .531 … .564 | pass |
| ice (freezing precip) | 29 | .35 / .06 / .24 | −.021 … .281 | pass (29 event days; FAR .60) |
| light snow | 153 | .58 / .23 / .48 | .076 … .132 | pass |
| freeze ≤ 32 °F | 549 | .83 / .66 / .70 | .096 … .176 | pass |
| cold ≤ 10 °F | 51 | .75 / .14 / .69 | −.040 … .152 | pass |
| heat ≥ 100 °F | 18 | .17 / .04 / .25 | −.125 … −.046 | **fail** — stays off |

Nine modes pass; precipitation ≥ 1.25" and heat fail and stay off. Display still needs the owner's explicit
OK. The live shadow (`event-ml-shadow.yml`, Q13) archives calls for every mode, with `passed_gate` per mode.

### Display (owner OK 2026-12-02)

The nine passing modes appear in each event's "at a glance" timeline as a slim "ML exp." line under the
matching weather row, for the latest 00Z GEFS run's days 1–2 only (hidden if that run is more than ~2.5 days
old). Cells show yes (✓) or no (–), with a tap detail naming the run. They are never counted in the "n/4"
model counts, and are labelled as model output, not a probability. Failed modes (precipitation ≥ 1.25",
heat) are archived in the shadow but never shown. Source: `data/event_ml/live/latest.json`.

## Observed-archive QC (Q14): precipitation at KBLV and KALN (design fixed 2026-12-03, before any rebuild)

Found while tracing the 312" station-day. Evidence from the raw ISD files for 2007, 2014 and 2023:

- **Several "routine" (FM-15) reports in one hour.** This happens at KBLV (1,100–2,300 hours a year) and
  KALN (2,900–3,400 hours a year); the other four stations have fewer than 10 such hours a year. The parser
  counts every FM-15 as routine, so it sums their P groups (double counting) and inflates the 20-report
  completeness check.
- **Bogus hourly P groups at KBLV.** "P2400" (24.00") appears 67 times in 2007 and 10 in 2014. 22 KBLV
  station-days total more than 6", up to 336".
- **Undercounting.** KALN annual totals are 4" (2007), 15" (2014) and 24" (2023) against about 30–42" at
  KSTL; KSET has 17" in 2019. This is consistent with sensor outages where a missing precipitation group is
  read as zero.

**Rules (applied to all stations, historical and live; written before any rebuild):**
1. One routine report per clock hour: the FM-15 with the latest minute in :45–:59 of that hour. Other
   reports count only for weather codes, gusts and temperatures. Completeness counts hours that have a
   routine report.
2. An hourly P group above 4.00" is invalid. That station-day's precipitation, rain and precipitation
   modes become missing (not zero); other modes are unaffected.
3. A routine report with a `PNO` remark (precipitation sensor not operating) makes that day's
   precipitation-based modes missing.
4. Station-years whose rebuilt annual total is under 50% of the median of the other complete stations are
   listed in the manifest. They are not changed or dropped automatically.

**Then:** rebuild `daily.csv.gz` and `live_daily.csv.gz`, and report how many fixed6_min5 region-day labels
change per mode. Labels for non-precipitation modes should not change except through rule 1's completeness
count. The frozen models are not retrained in this step. Whether to relabel, refit and re-test the affected
modes (another look at the test seasons) is the owner's decision, made with the label-change counts.

### Q14 result: rebuilt observed archive (2026-12-03)

`daily.csv.gz` was rebuilt from the same ISD files under the four rules. The KSTL 2024 total is 50.80" (GHCN
50.84"), and the largest station-day is now 9.05" (KSTL, 2022-07-26, a real record). fixed6_min5 region-day
labels, compared on days labelled in both versions:

| mode | events before | yes → no | no → yes |
|---|---|---|---|
| rain | 1,260 | 36 (3%) | 0 |
| precipitation ≥ 1.25" | 361 | **64 (18%)** | 0 |
| wind | 341 | 7 | 0 |
| thunderstorm | 1,332 | 9 | 0 |
| fog | 1,662 | 6 | 0 |
| drizzle | 2,469 | 47 (2%) | 0 |
| ice | 184 | 1 | 0 |
| light snow | 745 | 5 | 0 |
| freeze / cold / heat | 2,206 / 236 / 106 | 2 / 0 / 0 | 0 |

62 region-days drop out (fewer complete stations once duplicate routine reports stop counting). Rule 4
lists 17 low station-years, mostly KALN 2014–2024, plus KBLV 2006 and KFYG 2014. They are recorded, not
changed.

The frozen ML models were trained and tested on the old labels and are **not** retrained here. The passing
modes' labels changed by 3% or less. Heavy precipitation, which failed the gate, lost 18% of its events (false
KBLV/KALN totals). Whether to relabel, refit and re-test it (a further look at the test seasons) is the owner's
decision.

## Q15 short-range scoring design (written 2026-12-03 02:10 UTC, before any HRRR/RRFS day is scored)

- **Days and labels.** Central day D, region level, `fixed6_min5` labels from the live ASOS file (`data/asos_observed/live_daily.csv.gz`). A day without a label is skipped, never counted as "no".
- **Which forecast counts.** For each model and day D: the newest event-watch snapshot taken before 00:00 Central on D whose `short_range` point for D is complete (at least 23 hourly values). If none qualifies, that model has no call for D. HRRR and RRFS are scored separately, with the same yes rule each mode already uses for the global models.
- **Comparison, on the same days only.** Per mode: CSI of HRRR, of RRFS, and of the global n/4 count at each k = 1..4. Then the combined rule "n/4 + SR supporting ≥ k" for k = 1..6, against n/4 ≥ k alone.
- **Decision rule.** Add SR into the count, or weight it, only for a mode where both of these hold:
  - the combined rule's best CSI beats the best n/4-alone CSI;
  - the season-block bootstrap is replaced by a day-block bootstrap (one season only), and its 90% interval of the difference is not entirely below zero.
  Otherwise SR stays a separate pill. The owner decides before anything changes on the page.
- **When we look.** Not before 30 scored days and at least 10 observed event days for that mode. We look once per mode and record the result here, whatever it shows.
- **Limitations.** This is one cool season, from the snapshot cadence, at day 1 only (HRRR runs to 48 h, RRFS to 60 h). It is not a gate for the global models.

## Heavy-precipitation retest on Q14 labels: design (written 2026-12-03, before any refit or score)

The owner approved this on 2026-12-03 ("Yes, retest heavy precip on the cleaned labels").

**This is the third look at the 2020–2025 test seasons.**
- First look: the withdrawn run with the valid-day bug.
- Second look: the rerun, where heavy precipitation failed (CSI .23 against .24 for the GEFS members).

A pass here should therefore count for less than a first-look pass, and the report will say so.

**What changes.** Only the labels change, from the Q14 QC (invalid P groups and duplicate routine reports removed). Features, code, settings and seeds stay as they are.

**Tables.**
- `event_ml_tables.py` features depend only on the GEFS shards, so they are unchanged.
- The `y_*` columns are rebuilt with the same `labels_fixed6()` from the rebuilt `daily.csv.gz`.
- They are written to new files, `data/event_ml/tables/{reforecast,operational}_q14.csv.gz`. The original tables are kept as they are.
- Check: the feature columns must be byte-identical to the originals, and the run stops if they are not.

**Fit.**
- `event_ml_fit.run_mode` runs for `precipitation` only, with the same CLF, inner folds and cut-off search, on the Q14 reforecast table.
- Output goes to `data/event_ml/q14/frozen/precipitation.pkl`, plus a manifest with SHA-256 hashes, and `data/event_ml/q14/dev_report.json`.
- The existing frozen models and reports are never overwritten.
- The other 10 modes are not refit. Their labels moved by 3% or less, and the owner asked only about heavy precipitation.

**Test.**
- The test is the same `event_ml_test.evaluate` with the same pass checks: at least 10 event days; ML CSI at least as good as climatology and as the GEFS-member baseline; and neither bootstrap 90% interval entirely below zero.
- It runs on the Q14 operational table and writes `data/event_ml/q14/test_report.json`.

**Afterwards.**
- If it passes, nothing goes on the page until the owner says so. The live shadow would then run the Q14 model for this mode.
- If it fails, heavy precipitation stays off the page and the test seasons are not used for this mode again.

## Heavy-precipitation retest on Q14 labels: result (2026-12-03)

It passes all five checks, narrowly. This was the third look at the test seasons. Script: `scripts/event_ml_q14_precip.py`. Outputs: `data/event_ml/q14/` and `data/event_ml/tables/*_q14.csv.gz`.

**Label changes.**
- Reforecast table: 100 yes→no and 114 to missing.
- Operational table: 28 yes→no and 5 to missing.
- No label went no→yes. Feature columns were checked identical to the original tables.

**Development (leave-one-season-out).** CSI: ML .259, climatology .058, GEFS members .268. ML was slightly below the members here.

**Test (operational GEFS, 2020–2025; 158 events, 79 event days).**

| | ML | climatology | members | ML−clim 90% | ML−members 90% |
|---|---|---|---|---|---|
| both days | .229 | .062 | .216 | +.10 to +.23 | −.05 to +.08 |
| day 1 | .243 | .062 | .270 | | |
| day 2 | .215 | .062 | .168 | | |

- ML hit rate .31, false-alarm ratio .53, bias .66 (it under-calls). Brier skill against climatology is .18.

**Reading it.**
- ML's edge over the GEFS-member count is small and not significant. On day 1 the members do better; ML's advantage is all on day 2.
- This is a third look, and development showed no edge over the members. So this is the weakest pass of the 10 and should not be read as clear skill.
- It is off the page until the owner decides. If the owner approves, the live shadow would load `data/event_ml/q14/frozen/precipitation.pkl` for this mode only.

## Q8 design: do single GEFS members signal the precipitation-miss storms? (written 2026-12-03 12:10 UTC, before any member-level look)

**Question.** In 22 of 78 heavy storms (28%), the ensemble-mean cold liquid × 10 was below 3" at every heavy station ("Where heavy storms are lost"). Did any of the five archived GEFS members carry enough liquid? And how often does the same signal fire in storms that stayed below 4"? The analysis is descriptive: no fitting and no tuning.

**Storms and stations.**
- Every storm in `data/storm_total_ring/predictions.csv.gz`, using all of its stations (75 mi plus the 75–150 mi ring).
- Heavy means a station observed at least 4". Non-heavy means the storm's maximum observed was below 4".
- For both groups, the signal is taken over all of a storm's stations, not just the heavy ones, so the two groups are treated alike.

**Member signal.**
- For each member, compute cold liquid × 10 with exactly the code behind `physical_10to1`, applied to that member instead of the ensemble mean.
- The storm's member signal is the maximum over its stations and over the five members.
- The ensemble-mean signal is computed the same way and serves as the baseline.

**Fixed thresholds.** 3" and 4", for both signals. No other thresholds are tried.

**Report.** For each signal and threshold:
- how many of the 22 miss storms it flags;
- how many of all 78 heavy storms it flags;
- how many non-heavy storms it flags, which is the false-alarm cost;
- CSI at the storm level.

As secondary context only, the report also gives the medians of the storm maxima of PWAT, q700 and w700 for the 22 miss storms, the other heavy storms and the non-heavy storms.

**Data.**
- Member-level `precip24`, `t2m` and `t850` from the existing station shards: data branches `archive/gefs-stations` and `archive/gefs-stations-wide`, read-only.
- A storm missing a member or field stays out of that row and is listed; no values are filled.

**Use.** If max-member ≥ 4" catches a large share of the misses without many more false alarms than the mean, it becomes a candidate input for the heavy-snow ≥4" flag. Any such model would need its own pre-registered test; nothing from this report goes on the page.

## Display: heavy precipitation added (owner OK 2026-12-03)

The owner approved showing heavy precipitation ("Yes"). The page shows the Q14-label model (`precipitation_q14`, which passed its own retest) for this mode, in place of the original precipitation model, which failed.
- From the next init on, the shadow archive sets `passed_gate` on `precipitation_q14` from `data/event_ml/q14/test_report.json`.
- The 20261203 init, archived before the approval, keeps `passed_gate: false` and is not rewritten. The page reads the approved alias anyway.
- Caveats shown in the report stay true: it was a narrow pass on a third look, and the member count is better on day 1.

## Q8 result (2026-12-03)

`scripts/storm_member_signal.py` → `data/storm_member_signal/report.json`.
- Scope: 604 storms, 78 heavy, 22 precipitation-miss storms.
- Wide archive pinned at 3df286fe.
- The member mean reproduces `cold_precip_mm` exactly (max difference 7e-15 mm).
- Every row had member data.

**A coding slip, corrected and disclosed.** The first run defined the miss set using all of a storm's stations, which gave 12 storms. The design defines the 22 as in "Where heavy storms are lost", using only the ≥4" stations. I corrected the code to match the design. Both counts are in the report. The signals were always computed over all stations, as designed.

| signal (all stations) | flags of the 22 misses | heavy flagged (of 78) | non-heavy flagged | storm CSI |
|---|---|---|---|---|
| ensemble mean ≥ 3" | 10 | 66 | 66 | .458 |
| ensemble mean ≥ 4" | 3 | 50 | 46 | .403 |
| max member ≥ 3" | 14 | 70 | 111 | .370 |
| max member ≥ 4" | 12 | 68 | 91 | .402 |

**Reading it.**
- The wettest single member catches more of the misses: 12 of 22 at 4", against 3 for the mean. But it fires on about twice as many storms that stayed below 4" (91 against 46). Storm CSI is unchanged at 4" (.402 against .403) and worse at 3".
- So max-member liquid is not a usable ≥4" signal on its own. It trades misses for false alarms one for one.
- 10 of the 22 already had enough mean liquid at another station of the same storm. Those are partly placement misses (the precipitation fell at a different station), not amount misses.
- The storms that are short of liquid at every station (12 by the all-station rule) are mostly not rescued by any member: only 3 or 4 are flagged.
- Context: the miss storms are drier than the other heavy storms. Median PWAT is 14.7 mm against 19.6, and q700 is 3.0 g/kg against 4.0. That fits high-ratio, low-liquid snow better than missed precipitation. One example is storm 561: 9" observed from 0.58" of mean liquid × 10.

**Next.** No new candidate input for the ≥4" flag comes out of this. A snow-ratio signal for dry, cold storms is the better lead, but it would need its own design. Nothing here is displayed.

## Q11 design: untouched operational test of the dual-output heavy-snow model (written 2026-12-09 04:20 UTC, before any test data is pulled or the freeze is run)

Owner context 2026-12-09: ChatGPT is paused on this project; the owner had PR #109 (Q7 freeze publication)
merged, and Claude takes over Q7 and Q11. Nothing below has been run; no 2020–2025 snow label or
operational GEFS profile has been opened. This design is fixed before any of it is.

**Model under test.** The Q7 frozen bundle `data/storm_total_frozen/v1` from `freeze-dual-snowfall.yml`
(manual dispatch, development seasons 1999–2019 only, four heads, SHA-256 in its manifest). It is fitted
once; if the run fails before publishing, it is fixed and rerun, but never refitted after any test data
exists. Prediction is `freeze_dual_snowfall.predict()` unchanged: regime routing at
`cold_precip_mm >= 5.08`, negative outputs clamped to 0, `heavy_signal_ge4 = weighted head >= 4.0"`.

**Test storms and labels.** Seasons 2020-10-01 to 2025-08-24 (same window as the hindcast gate). Labels are
built by the `storm_total_ring` rules unchanged (same 540 stations, same GHCN-Daily snowfall rules, same
storm clustering, trace = 0, missing reports stay missing and drop the station-event, never filled). The
label script is run on the test window once, before any prediction exists; label counts are recorded first.

**Features.** Init S (the 00Z init on the storm start day), the same 13 base + 10 vertical features, built
from the operational GEFS archive (`noaa-gefs-pds`, the system the live adapter would read) at the same
points, members, steps and fields as the wide reforecast archive (commit 3df286fe). Before extracting,
the operational `.idx` inventories are checked for every field (names and levels only, no values). If a
feature has no operational equivalent, the test is reported as not runnable as designed; no substitute
field and no zero fill. Station-events with any missing feature are dropped and counted. A feature value
outside its recorded development range is kept (the model is scored as it would run) and counted per
feature in the report.

**Scope.** Primary: all 540 stations (the training scope). Development had 78 heavy storms in 20 winters
there, so about 20 are expected in five test seasons; the 75 mi stations alone (27 in 20 winters, about 7
expected) would likely miss the 10-storm floor. The 75 mi result is reported as secondary only.

**Metrics (storm level, as `dual_output.summarize`).** Heavy flag: hits, misses, false alarms, CSI
(storm forecast heavy if any station's flag is on; observed heavy if any station ≥ 4"). Amount head:
storm-weighted MAE overall and on observed-≥4" storms. Baseline: 10:1 on GEFS ensemble-mean cold liquid,
same rows. Climatology: always-heavy CSI (the observed heavy-storm rate). Season-block bootstrap, 2,000
draws, seed 11.

**Pass (all required).** (1) at least 10 observed heavy storms in the primary scope; (2) heavy-flag CSI
≥ climatology CSI; (3) heavy-flag CSI ≥ 10:1 CSI, or the 90% season-block interval of (model − 10:1) CSI
not entirely below zero; (4) amount head's storm-weighted MAE on observed-≥4" storms not worse than 10:1
with the 90% interval of (model − 10:1) not entirely above zero. Scored once; no change after results; a
fail keeps heavy snow off the page and the result is reported as is.

**After a pass.** Live shadow (Q7) with forecast-selected 1–3 day windows only, archived, not displayed;
display only on the owner's explicit OK.

**Order of work (one unit per cycle).** (a) this design; (b) dispatch the freeze, check the bundle and
manifest, merge its archive PR; (c) test labels; (d) `.idx` field check, then operational extraction for
the init-S dates of labelled storms only; (e) score once, report.

### Q11 design amendment (2026-12-09 10:10 UTC, still before any test data is pulled)

Reading `storm_total_ring.build()` showed that storm windows are selected from the GEFS forecast itself:
each point's daily series is the 24 h-lead ensemble-mean precipitation of every 00Z init
(`L.find_events` on that series: wet ≥ 1.0 mm, 1–3 days, dry ring ≤ 0.25 mm), and only then are GHCN
reports summed over each window. So labels cannot come before the operational extraction. Corrected
order: (c) `.idx` field check (names and levels only); (d) operational extraction for every 00Z init
2020-10-01..2025-08-24 at the 540 points: the 24 h-lead core fields for window selection plus the
profile fields used by init S, same members/steps as the wide archive (not just the init-S dates of
pre-labelled storms, which was wrong); (e) windows + labels by the unchanged ring rules, counts recorded
before any prediction; (f) score once. Everything else in the design is unchanged.

### Q11 step (c): operational `.idx` field check (2026-12-09 12:15 UTC; names and levels only, no values read)

Inventories of `noaa-gefs-pds` `pgrb2a`/`pgrb2b` 0.5° files for inits 2020-10-01, 2023-01-15 and
2025-08-01, members gec00 and gep04, at +12, +24 and +72 h: every field the model needs is present in all
18 combinations: TMP 2 m, TMP 850 (a); APCP surface as 6 h buckets ("18-24 hour acc fcst", a, summed to
24 h exactly as `gefs_stations.py` does); TMP 925, TMP 700, VVEL 850, PWAT (a); TMP 800, TMP 600,
SPFH 700, VVEL 700 (b). The test is runnable as designed; no substitute fields.

Notes fixed now, before extraction: members c00, p01–p04 map to gec00, gep01–gep04 (as Q10). The
operational files are on the 0.5° grid, not the reforecast grid, so each station uses its nearest
operational 0.5° point (found from real GRIB messages, as Q10 did), recorded per station in the test
manifest; stations sharing a point share its values. This grid difference is part of what the untouched
test measures.

### Q11 step (e): test labels, counts recorded before any prediction (2026-12-09 about 20:05 UTC; first written as 20:40)

`scripts/storm_total_ops_labels.py` → `data/storm_total_ops/` (observations, labels, label_counts.json).
Operational extraction complete (967/967 inits, 0 exhausted). GHCN-Daily SNOW for the 540 stations,
Oct–Mar 2020-10..2025-03, same quality rules: 233,652 report rows. Windows and labels by the unchanged
ring rules on each station's own operational 24 h precipitation. No model was loaded.

| scope | station-events | stations with events | storms | storms with a station ≥ 4" | station-events ≥ 4" |
|---|---|---|---|---|---|
| combined (primary) | 7,834 | 356 | 142 | 13 | 310 |
| inner (75 mi) | 2,069 | 95 | 103 | 8 | 75 |
| ring | 5,765 | 261 | 141 | 13 | 235 |

Rejected for incomplete reports: inner 4,813, ring 13,175 (many development-era stations report less
or not at all after 2019). The primary scope has 13 heavy storms, so pass condition (1) (≥ 10) holds;
fewer than the ~20 expected, so the CSI intervals will be wide. Next: features at init S and the single
score, exactly as designed.

## Q16 design: which global model forecasts our snow best? (owner request 2026-12-09; written before any archive data is pulled or any score is looked at)

Trigger: a local forecaster's claim that the Canadian (GEM) should be trusted for snow. Question: at 1, 3
and 5 days ahead, how do GFS, ECMWF, GEM and ICON compare on St. Louis-area snow storms? Research only;
nothing is displayed or weighted on the page without the owner's OK.

**Forecasts.** Open-Meteo Previous Runs archive (`previous-runs-api.open-meteo.com`, the service the page
already uses), hourly `*_previous_day{1,3,5}` at the 8 page locations and the inner GHCN stations. The
earlier `scripts/hindcast.py` run (KSTL, 2024–2026) showed coverage only (scores were not looked at):
5-day snowfall from GEM and ICON from late Jan 2024, GFS from Dec 2024, and no ECMWF snowfall under
`ecmwf_ifs025`. Step 1 probes the archive (counts of non-null values only, per model name, variable,
lead and month) to fix the period and the ECMWF route before anything is scored.

**Same variable for every model.** If any model lacks archived snowfall, all four are scored from one
common derivation (hourly precipitation where 2 m temperature ≤ 0.5 °C, 10:1), so no model is advantaged
by its own snow scheme; native snowfall is reported as a secondary comparison where all four have it.

**Observations and clocks.** GHCN-Daily snowfall (2020–2025 already on main; later seasons fetched the
same way), compared only as clock-independent storm totals: windows from the observed precipitation with
the `storm_total_labels` rules (1–3 wet days, dry ring), totals over S-1..E+1, the same windows for all
models; model totals summed over the same span. No daily matching that would assume an observation time.

**False alarms.** Model storms are also found the same way from each model's own forecast precipitation;
a model storm with < 1" observed in its window is a false alarm for that model.

**Metrics, per model and lead.** Storm-level ≥ 1" and ≥ 4" hits, misses, false alarms, CSI; frequency bias
(forecast ÷ observed storm count); storm-weighted MAE on observed storms; season-block bootstrap 90%
intervals of each model minus the others (2,000 draws, seed 16). Ranking claims only where an interval
clears zero. If there are fewer than 10 observed ≥ 1" storms in the period, the result is reported as
"not enough storms" without a ranking.

### Q11 step (f): result, scored once (2026-12-09 22:30 UTC)

Scorer `scripts/storm_total_ops_score.py` merged before it ran (PR #183); output `data/storm_total_ops/score.json`.
Frozen bundle SHA-256 matched. All 7,834 labelled station-events had complete init-S features (0 dropped).
Kept outside the development range (counted, not removed): t850_pw_c 102, t2m_pw_c 74, t850_min_c 32,
cold_precip_mm 25, marginal_precip_mm 19, t925_pw_c 4, w700_min 3, warm_layer_pw_c 1 station-events.

**Primary (540 stations): PASS.** 142 storms, 13 with a station ≥ 4".

| storm-level ≥ 4" | hits | misses | false alarms | CSI |
|---|---|---|---|---|
| frozen model (weighted head ≥ 4") | 8 | 5 | 3 | 0.50 |
| 10:1 on GEFS cold liquid | 8 | 5 | 11 | 0.33 |
| always heavy (climatology) | | | | 0.09 |

CSI model − 10:1: 90% season-block interval 0.086 to 0.247. Storm-weighted MAE on observed ≥ 4"
station-events: model 2.67", 10:1 3.81"; interval of the difference −2.49" to +0.37" (not entirely above
zero). Checks 1–4 all pass. Secondary (75 mi stations): 103 storms, only 8 heavy, so it fails the 10-storm
floor as expected; CSI 0.50 vs 0.33, MAE 2.41" vs 5.56".

Reading: the model catches the same heavy storms as 10:1 but with far fewer false alarms (3 vs 11), and its
amounts on heavy storms are closer. 13 heavy storms is a small test, just above the floor; it still misses
5 of 13. Per the design, next is the live shadow (Q7): archived, not displayed. Display only on the
owner's explicit OK.

### Q16 step 1: archive availability (2026-12-09, probe run 48413478554; counts only, nothing scored)

Raw counts on data branch `archive/q16-probe`. Cold-season months (Oct–Mar, Oct 2021 – Dec 8 2026) where
the hourly lead-1 and lead-5 values are ≥ 90% non-null at KSTL:

| model name | snowfall | precipitation, 2 m temperature |
|---|---|---|
| cmc_gem_gdps (= gem_global, gem_seamless) | 17 months from 2024-02 | 17 from 2024-02 |
| icon_global (= icon_seamless) | 17 from 2024-02 | 17 from 2024-02 |
| ncep_gfs_global (= gfs_seamless) | 12 from 2025-01 | precip 17 from 2024-02 |
| ecmwf_ifs025 | none | 16 from 2024-03 |
| ecmwf_ifs | 8 from 2025-10 | 8–9 from 2025-10 |
| ecmwf_ifs04 / ecmwf_aifs025 / ncep_gfs025 | none | short or none |

Consequences, applying the design as written: ECMWF has no archived snowfall over the common period, so
all four models are scored from the common derivation (hourly precipitation where 2 m temperature ≤ 0.5 °C,
10:1) using cmc_gem_gdps, icon_global, ncep_gfs_global and ecmwf_ifs025. Common period: 2024-03 through
2026-03 plus Oct–Nov 2026 as available (about two winters). Native snowfall is a secondary comparison for
GEM, ICON and GFS from 2025-01 only, without ECMWF. With two winters, the season-block bootstrap has only
two or three blocks; if that leaves no usable interval, storm-level bootstrap is reported instead and
labelled as such (decided now, before any score).

### Q16 step 2: scoring stations and data pull (2026-12-10 00:20 UTC, before any forecast or report is pulled)

Stations: the 65 inner GHCN stations (data/gefs_stations manifest) within 60 km of downtown St. Louis,
chosen to keep the Open-Meteo pull inside its free daily volume (4 models × 4 periods × 5 batches = 80
requests). The 8 page towns have no snowfall reports of their own and are not scored. Pull:
`scripts/q16_fetch.py` via `q16-fetch.yml` to the data branch `archive/q16-data` (add-only, resumable):
hourly precipitation, 2 m temperature and snowfall at previous_day 1/3/5 for cmc_gem_gdps, icon_global,
ncep_gfs_global and ecmwf_ifs025, periods 2024-02..03, 2024-10..2025-03, 2025-10..2026-03,
2026-10-01..12-07; GHCN-Daily PRCP and SNOW rows for 2024–2026 kept raw.

### Q16 step 3: scoring details fixed before any score (2026-12-10 02:20 UTC)

Data pull complete (80/80 forecast batches, 56,643 GHCN rows; two runs, the first paused by the Open-Meteo
rate limit). `scripts/q16_score.py` (merged before it runs; writes `data/q16/score.json` once) fills in what
the design left open: model totals are summed from S-2 12Z to E+2 06Z so they cover report days S-1..E+1 for
both morning and midnight observers (the same span for every model); a station-event is kept only if all
four models have every hour at every lead; a false alarm is a model-lead's own storm (from its own daily
precipitation) with ≥ T at some station that overlaps no observed storm reaching T; storms from 2024-03 on.

### Q16 result: not enough storms, no ranking (2026-12-10 04:20 UTC, scored once)

`data/q16/score.json` (scorer merged unrun in PR #187). 387 station-events at 30 stations, 56 storms from
2024-03 on, but only **5 observed storms with ≥ 1"** (2 with ≥ 4"), in seasons 2024 and 2025. That is below
the design's floor of 10, so the result is "not enough storms": no model is ranked and no interval is used.
Descriptive counts only (≥ 1" hits / misses / false alarms; storm-weighted MAE):

| lead | GEM | ICON | GFS | ECMWF |
|---|---|---|---|---|
| day 1 | 5/0/4, 1.50" | 5/0/1, 1.63" | 5/0/2, 2.42" | 5/0/2, 1.69" |
| day 3 | 5/0/5, 1.94" | 4/1/4, 2.58" | 5/0/3, 5.51" | 5/0/4, 1.61" |
| day 5 | 5/0/3, 2.10" | 4/1/2, 3.23" | 2/3/3, 3.33" | 5/0/6, 3.05" |

With 5 storms, a single storm moves any of these a lot; none of it supports "use the Canadian for snow" or
the reverse. The archive only reaches back to early 2024, so the honest path is to let storms accrue:
the same scorer can be rerun as a new, separately dated score after this winter (design unchanged), and
the result reported then.

## Q7 live shadow design (2026-12-10 06:20 UTC; written before any shadow output exists)

After the Q11 pass, the frozen `data/storm_total_frozen/v1` model runs live in shadow: computed and archived,
never displayed, no owner-visible number until the owner says so.

- **Inputs.** Each day's 00Z operational GEFS (gec00, gep01–gep04, 0.5°), the same 11 fields, steps and
  points as Q11 (`gefs_stations_ops` code path), at the 540 stations. A run with any field missing writes
  nothing for that day (no fill).
- **Windows.** Forecast-selected only: `storm_total_labels.find_events` on each station's 24 h-lead
  ensemble-mean precipitation from the same init, storms starting 1–3 days ahead (init S-1..S-3 relative
  to the start), so the shadow is tested at leads the page would actually use. A storm already under way
  is not scored.
- **Output.** One add-only file per init on a data branch: station, window, features, the unweighted
  amount, the weighted signal and the ≥ 4" flag, 10:1 for comparison, bundle SHA-256 and code revision.
- **Scoring (after the season, once).** Same labels and metrics as Q11 (storm-level heavy-flag CSI vs
  10:1 and climatology, heavy-storm MAE), per lead 1/2/3 days; reported as is, whatever it shows. Q11 was
  at lead 0 (init S); leads 1–3 are new and may score worse.
- **Not in scope.** Display, retraining, threshold tuning. Any change makes a new frozen version and a new
  untouched test.
- **Order.** (a) this design; (b) shadow script reusing `gefs_stations_ops.extract` for one init and its
  tests; (c) daily workflow on a data branch; (d) first season's score.

### Q7 step (b)/(c): shadow script and daily workflow (2026-12-10 10:30 UTC)

`scripts/storm_total_shadow.py` (+ 3 tests) and `storm-total-shadow.yml` (daily 07:17 UTC on the 00Z init;
data branch `archive/storm-total-shadow`, add-only). Mechanics fixed by the code, as the design allowed:
core leads extended to 24–168 h and profile steps to 12–120 h (same messages and checks as Q11); the window
series for one init is days I..I+6 from that init plus day I-1 from the previous day's archived lead-24
values, so lead-1 storms are only selected when yesterday's shadow exists; storms must start at I+1..I+3
and end by I+4 (the dry ring must fit in the 7 days). Smoke test on the 2026-12-10 00Z init (output kept
local, not archived): extraction complete in 47 s, windows selected and scored; values not looked at for
any decision. Nothing displayed.
