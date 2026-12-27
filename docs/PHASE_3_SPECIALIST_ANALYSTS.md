# Phase 3 — specialist analysts, scoring and consensus

## Specialist panel

The scheduled production cycle (`python -m ub200_intelligence.specialist_runtime`) produces and persists separate pre-match forecasts. The API endpoint `GET /api/v1/matches/{match_id}/analysts` exposes the stored forecasts and latest consensus for a fixture. The stateless `POST /api/v1/analysts/specialists/analyze` remains available for diagnostics. The panel includes:

- `form`: recent goals scored/conceded, shrunk toward competition priors;
- `attack_xg`: xG produced versus opponent xGA; requires paired xG coverage;
- `defence`: recent goals conceded and defensive resistance;
- `venue`: home-only performance versus opponent away-only performance;
- `head_to_head`: direct meetings, only when at least five are available and with strong shrinkage toward league priors.

Every analyst returns a 1X2 probability vector, expected goals, evidence count, coverage and a plain-language explanation. Each input is filtered strictly before kickoff by the underlying feature functions. An analyst is omitted when its minimum evidence requirement is not met; missing xG is never treated as zero.

## Scoring and measured weights

The production cycle settles stored forecasts after matches finish, then evaluates their actual results with a chronological split. The diagnostic endpoint `POST /api/v1/analysts/consensus/evaluate` accepts a supplied historical dataset. The evaluator:
1. rejects forecasts issued at or after kickoff, duplicate analyst/fixture rows and inconsistent results;
2. splits fixtures chronologically;
3. fits non-negative simplex weights on the older training segment by minimizing multiclass log loss;
4. reports Brier score, log loss, coverage, observation count, a 0–100 score and confidence on the later holdout only;
5. reports consensus Brier/log loss and mean total-variation disagreement.

The 0–100 analyst score is `100 × (1 − Brier/2)`, floored at zero. It is a transparent score derived from the held-out Brier loss, not an opinion score. Weights are fitted from older forecasts and do not use holdout outcomes. Insufficient training sample, holdout sample or analyst coverage returns `insufficient_evidence`, with no learned weights.

## Comparison and confidence

Analyst conclusions are compared on the same future validation fixtures. Brier and log loss measure probability quality; disagreement measures the average total-variation distance between each available analyst and the weighted consensus. Confidence combines validation sample volume, held-out Brier quality and agreement. It is an evidence-strength index, not the probability that a result will occur.

## Most likely vs best value

The existing decision service continues to return two separate fields:
- `most_likely_result`: the highest calibrated 1X2 probability;
- `best_value`: a candidate only if market-specific OOS validation, fresh complete bookmaker odds, positive expected value, market edge and the independent confidence gate all pass.

A likely outcome is not automatically value. Missing odds or OOS validation means no value claim.

## Production boundary

The specialist endpoint returns independent forecasts; the consensus endpoint learns and validates weights from supplied historical forecast/outcome records. The learned weights are explicitly candidates and are not automatically wired into the production prediction model. No empirical result is claimed until real historical specialist forecasts are collected and evaluated on a later untouched period. No betting, stake calculation, bookmaker action, database write or publication is performed by these endpoints.
