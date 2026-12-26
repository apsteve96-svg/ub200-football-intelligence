# Decision backend: most likely outcome vs best value

## Two independent decisions

- **Most likely result**: the 1X2 outcome with the highest calibrated model probability. It is a modal outcome, not a betting recommendation.
- **Best value**: a priced selection only when its expected value and edge over the de-vigged market exceed configured thresholds.

For a selection with model probability p and decimal odds o:
- fair odds = 1 / p
- expected value = p × o − 1
- bookmaker implied probability = 1 / o
- de-vigged market probability = (1/o) / sum(1/o) for all outcomes in the same bookmaker, market and snapshot
- market edge = model probability − de-vigged market probability

The default gates are p >= 50%, expected value >= 3%, market edge >= 2%, fresh odds <= 180 minutes, and confidence >= 50%. These are conservative engineering defaults, not empirically optimized thresholds. They must be backtested and calibrated per market/competition before production activation.

## Confidence

The 0-1 evidence index combines historical sample volume, OOS calibration sample volume, ECE, data coverage, source quality and odds freshness. Missing/poor calibration or fewer than 100 historical observations / 200 calibration matches adds explicit warnings and caps confidence below the acceptance threshold. It is not the probability that a bet wins.

## API

POST `/api/v1/decision/analyze` accepts:
- calibrated probabilities by market and selection;
- odds quotes with bookmaker and timezone-aware capture timestamp;
- sample size, calibration sample count, ECE, data coverage and source quality.

It returns `most_likely_result`, `best_value`, `confidence`, `status`, and French explanations. No quote means no value decision. Stale/future quotes are ignored. The endpoint does not place bets and does not modify existing prediction outputs.

## Integration safety

The API receives probabilities explicitly and does not fabricate them from raw scores. The existing prediction engine remains unchanged. Before production integration, connect the endpoint to validated per-market calibration artifacts and stored odds snapshots, then test the full pipeline chronologically against the existing model and strongest individual market baseline.
