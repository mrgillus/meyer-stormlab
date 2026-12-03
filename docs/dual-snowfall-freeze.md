# Q7: freeze dual snowfall heads (2026-12-03)

Bounded first step, no operational test data, inference publication or promotion.
Reuse storm_total_ring.build() init-S rows and the exact transfer benchmark
features, tree hyperparameters and 5.08 mm regime. Fit four trees on all
development rows (general and in-regime, each unweighted and weighted 1+y).
Preserve development seasons through 2019, including the existing edge winter.
Fail if any row is outside 1999–2019 season or has nonfinite features/target.
Record input row fingerprint, archive provenance, exact source and wide archive
commits, dependency versions, feature order, regime and artifact SHA256.
Record per-feature training ranges for later inference safeguards.
Never overwrite an existing output directory. No scheduled retraining.
Tests: synthetic rows exercise exact regime boundary, weight routing, rejection
of nonfinite and out-of-period rows, artifact round trip and overwrite rejection.
CI will test on synthetic data only; full development fit is a separate manual
workflow step, pending review. Do not use operational 2020–2025 observations.
The eventual live adapter must reproduce forecast-selected 1–3 day windows,
rather than treating arbitrary daily windows as equivalent to training events.
