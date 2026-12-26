# Context specialist analysts

This module adds six pre-match specialists alongside the existing team-performance analysts.

| Analyst | Evidence components | Interpretation |
|---|---|---|
| availability | availability index, suspensions | Whether the available squad is strong relative to its own baseline |
| lineup | confirmed/probable starters, formation stability | Expected XI certainty and continuity |
| player_impact | key-player contribution, depth, player form | Individual contribution and replacement quality |
| schedule_fatigue | rest advantage, congestion, travel load | Relative physical/logistical burden |
| head_to_head | recent and venue-specific H2H | Contextual matchup history, never a substitute for current form |
| tactical_matchup | pressing, transitions, set pieces | Team-style compatibility |

## Evidence contract

Each evidence item must contain:
- a normalized score from 0 to 100, where 50 is neutral and direction is from the evaluated team's perspective;
- a source-quality value from 0 to 1 and a source name;
- a timezone-aware collection timestamp;
- a status: `confirmed`, `probable`, `reported`, or `observed`;
- a sample size where relevant.

Only evidence collected at or before the requested `as_of` cutoff is eligible. Future-dated evidence is discarded. If multiple items have the same component key, only the newest admissible item is used.

## Scoring and confidence

The score is a weighted average over available components. Missing components are not imputed as zero; coverage is reported separately. Confidence combines source quality, exponential freshness decay (component-specific half-life), evidence status, sample sufficiency, and component coverage.

Status changes confidence, not the underlying score:
- confirmed: 1.00
- observed: 0.90
- probable: 0.65
- reported: 0.35

This explicitly prevents a rumour about an injury from being treated as a confirmed absence. The availability component score itself must be computed upstream from verified player availability and player importance; this module does not infer injuries from news text.

## Integration and production restrictions

These analysts are currently an independent scoring layer. They do not alter Dixon-Coles, market probabilities, selections, or publication decisions. In particular:
- do not treat H2H as a strong predictive factor without chronological out-of-sample proof;
- do not use a probable XI as a confirmed lineup;
- do not double-count player absences already reflected in team-level form/features;
- retain provider, source URL/reference, collection time, and status in the evidence pipeline;
- validate every analyst separately by competition and market, using walk-forward splits;
- promote a component only if it improves out-of-sample Brier/log-loss or relevant score metrics without degrading calibration.

The scores are descriptive indices, not probabilities and not betting recommendations.
