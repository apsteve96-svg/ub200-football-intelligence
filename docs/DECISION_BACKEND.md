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
- sample size, calibration sample count, ECE, data coverage, source quality and data age;
- a separate OOS validation record for each market (at least 200 validation matches and ECE <= 0.08).

It returns `most_likely_result`, `best_value`, `confidence`, `status`, and French explanations. No quote, incomplete bookmaker market, stale/future quote, or missing market-specific OOS evidence means no value decision. Confidence freshness is based on the supplied age of match data, not the age of odds. The endpoint does not place bets and does not modify existing prediction outputs.

POST `/api/v1/analysts/consensus/evaluate` accepts historical specialist forecasts with kickoff, issue time, analyst identifier, 1X2 probabilities and actual outcome. It fits specialist weights on the older chronological segment and reports reliability and consensus metrics on the later holdout. It always returns `activation_allowed=false`; the learned weights are candidates only.

## Integration safety

The API receives probabilities explicitly and does not fabricate them from raw scores. The existing prediction engine remains unchanged. Before production integration, connect the endpoint to validated per-market calibration artifacts and stored odds snapshots, then test the full pipeline chronologically against the existing model and strongest individual market baseline.


## Current integration boundary

These are calculation endpoints, not autonomous data-to-decision endpoints yet. The caller must supply calibrated probabilities, provenance-aware source quality, per-market OOS evidence and bookmaker-specific complete odds snapshots. The endpoint does not claim to verify those claims against the SQLite archive. The next integration step is to load these artifacts directly from the database and preserve bookmaker identity in odds storage; until then, production activation remains disabled.


## SQLite-backed read-only endpoint

GET `/api/v1/matches/{match_id}/decision` calculates from the persisted model prediction, the exact matching market-probability snapshot, rolling chronological OOS calibration evidence for the fixture's competition, source observations, and bookmaker-specific odds rows. The endpoint is protected by the same bearer-token guard as the other API routes and uses the query-only SQLite adapter.

The Odds API collector now retains individual bookmaker prices in `market_quote_snapshots` alongside the existing aggregate cache. De-vigging therefore uses a complete outcome set from one bookmaker, one market/line and one timestamp; it never combines best prices from different books. Legacy databases without this table remain readable but cannot produce a value candidate until the production writer initializes the new schema and fresh bookmaker quotes are collected.

The endpoint rejects fixtures whose kickoff has passed, requires the exact stored prediction timestamp for its market probabilities, and computes calibration evidence strictly before kickoff. Totals and handicap lines are separated before probability normalization. Missing predictions, market probabilities, bookmaker quotes, source freshness or OOS evidence result in abstention rather than inferred values. All operations are reads; there is no bet placement, write, or publication path.
