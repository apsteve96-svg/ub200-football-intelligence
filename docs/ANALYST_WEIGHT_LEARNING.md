# Evidence-based analyst weights, comparison and confidence

## What the weights mean

Weights are learned from each specialist's *market probability forecasts*, not
hand-picked from subjective importance scores. Each forecast must have a timestamp strictly before kickoff and be a
three-way probability vector (home/draw/away) produced before kickoff and
paired with the final result. Raw 0-100 analyst scores are not probabilities:
they must first be mapped by a separately calibrated, leakage-safe model.

## Learning procedure

1. Join forecasts by fixture and analyst; keep only pre-kickoff forecasts.
2. Sort fixtures chronologically.
3. Keep analysts with at least 60% coverage and require at least two.
4. Fit non-negative weights summing to one on the older 70% of fixtures by
   minimizing multiclass log loss.
5. Evaluate the resulting weighted consensus on the later 30%, never used for
   fitting.
6. Report per-analyst OOS Brier score, log loss, sample count, coverage and
   learned weight. Report consensus Brier/log loss separately.
7. Report disagreement as mean total-variation distance between each present
   analyst probability vector and the consensus.

The default minimum is 200 distinct fixtures. Below this, no learned weights
are emitted and confidence is zero. Weights from this module are
`validated_candidate` only; promotion requires a separate rolling-origin
multi-season test, minimum per-competition samples, calibration gates and
evidence that the consensus beats the strongest individual analyst and
existing production baseline.

## Justified confidence

Confidence is a 0-1 evidence index, not a probability of winning. It combines:
- OOS validation sample factor (capped at the configured minimum);
- mean OOS Brier quality;
- analyst coverage;
- agreement between independent analyst probability vectors.

Each analyst's confidence additionally uses its OOS observation count,
coverage and Brier quality. Poorly performing or poorly covered analysts
receive lower confidence and their fitted weight should naturally fall.
Agreement does not imply correctness; Brier/log loss and calibration remain
necessary.

## Comparison and abstention

The report compares each analyst's own OOS metrics with the consensus. A
consensus is not production-eligible merely because weights sum to one.
Abstain if sample, coverage, calibration, or baseline-superiority requirements
are not met. Do not infer missing forecasts as zero probability, and do not
replace missing evidence with a neutral score.

No empirical weights are hardcoded. The code returns no weights until a
sufficient historical forecast/outcome dataset exists. The currently stored
historical final-score archive alone cannot reconstruct genuine pre-match
analyst probabilities or historical confidence; it must not be used to invent
them.
