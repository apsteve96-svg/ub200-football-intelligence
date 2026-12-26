# UB200 specialist analysts and scoring system

## Purpose

The analyst panel converts verified, pre-kickoff team profiles into six
interpretable descriptive indices (0–100): form, attack, defence, chance
creation, discipline and data reliability. These are not probabilities,
predictions, betting tips or guarantees. The probability engine remains the
calibrated model and may abstain independently.

## Specialist weights

| Specialist | Weight | Signals |
|---|---:|---|
| Form | 20% | Points per match (65%), goal difference per match (35%) |
| Attack | 25% | Goals per match (40%), xG (35%), shots on target (25%) |
| Defence | 25% | Goals conceded (45%), xGA (35%), clean-sheet rate (20%) |
| Chance creation | 15% | Shots (35%), big chances (40%), corners (25%) |
| Discipline | 5% | Fouls (30%), yellow cards (45%), red cards (25%) |
| Data reliability | 10% | Mean coverage of paired/observed advanced-stat families |

Each raw signal is linearly mapped to a bounded 0–100 scale using fixed,
documented football reference ranges. Higher is better after direction is
accounted for. Scores are not league percentiles; future calibration may
replace fixed ranges only through versioned backtests.

## Missing data and confidence

- A null metric is excluded; it is never silently converted to zero.
- Remaining component weights are renormalized within that specialist.
- Overall specialist weights are renormalized over available specialists.
- `available_weight` reports how much of the intended weight was observed.
- Confidence combines observed weight with sample size (10 matches saturates
  the sample component). It is a coverage indicator, not statistical certainty.
- Fewer than five prior matches causes abstention by default.
- The caller must build TeamProfile strictly before kickoff. Same-day leakage
  and post-kickoff events are prohibited.

## Interpretation and boundaries

- Team score: descriptive strength on the available evidence.
- Matchup delta: home score minus away score; positive means home-side edge.
- Reliability is a data-coverage analyst, not a measure of team quality.
- Injury, suspension, confirmed lineups, referee, travel/rest and weather are
  not scored yet. They must be added as separate evidence-backed analysts only
  after their data contracts include source, collected_at, status, freshness
  and a strict pre-match cutoff. Rumours must never be labelled confirmed.
- Analysts are diagnostic features. Do not average them into market
  probabilities or publish selections without out-of-sample calibration,
  leakage tests and explicit promotion review.
