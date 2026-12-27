"""Chronological paired evaluation for context analyst challengers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import log
from typing import Iterable

OUTCOMES = ("H", "D", "A")


@dataclass(frozen=True, slots=True)
class PairedForecast:
    match_id: str
    competition_id: str
    kickoff: datetime
    issued_at: datetime
    outcome: str
    baseline: tuple[float, float, float]
    context: tuple[float, float, float]

    def __post_init__(self):
        if self.kickoff.tzinfo is None or self.issued_at.tzinfo is None:
            raise ValueError("kickoff and issued_at must be timezone-aware")
        if self.issued_at >= self.kickoff:
            raise ValueError("forecasts must be issued before kickoff")
        if self.outcome not in OUTCOMES:
            raise ValueError("outcome must be H, D, or A")
        for values in (self.baseline, self.context):
            if len(values) != 3 or any(p < 0 or p > 1 for p in values):
                raise ValueError("each probability vector must have three values in [0,1]")
            if abs(sum(values) - 1) > 1e-6:
                raise ValueError("probabilities must sum to one")


def _metrics(rows, field):
    brier = logloss = 0.0
    for row in rows:
        probabilities = getattr(row, field)
        target = OUTCOMES.index(row.outcome)
        brier += sum((p - (i == target)) ** 2 for i, p in enumerate(probabilities))
        logloss -= log(max(1e-12, probabilities[target]))
    n = len(rows)
    return {"brier": brier / n, "log_loss": logloss / n}


def evaluate_context_challenger(
    forecasts: Iterable[PairedForecast], *, minimum_matches: int = 200,
    minimum_validation_matches: int = 200,
    minimum_per_competition: int = 50, minimum_competitions: int = 3,
):
    """Evaluate a context-enhanced forecast only on a later chronological holdout."""
    rows = sorted(forecasts, key=lambda item: item.kickoff.astimezone(timezone.utc))
    if len({row.match_id for row in rows}) != len(rows):
        raise ValueError("duplicate match_id in paired forecast dataset")
    if len(rows) < minimum_matches:
        return {"status": "insufficient_evidence", "matches": len(rows)}
    split = (len(rows) * 7) // 10
    validation = rows[split:]
    if len(validation) < minimum_validation_matches:
        return {
            "status": "insufficient_validation_sample",
            "matches": len(rows), "validation_matches": len(validation),
            "minimum_validation_matches": minimum_validation_matches,
        }
    counts = {}
    for row in validation:
        counts[row.competition_id] = counts.get(row.competition_id, 0) + 1
    covered = {key: value for key, value in counts.items() if value >= minimum_per_competition}
    if len(covered) < minimum_competitions:
        return {
            "status": "insufficient_competition_coverage",
            "matches": len(validation), "competition_counts": counts,
        }
    baseline = _metrics(validation, "baseline")
    context = _metrics(validation, "context")
    improvement = {
        key: round(baseline[key] - context[key], 6) for key in baseline
    }
    passed = all(value > 0 for value in improvement.values())
    return {
        "status": "challenger_passed" if passed else "challenger_rejected",
        "train_matches": split, "validation_matches": len(validation),
        "competition_counts": counts, "baseline": baseline, "context": context,
        "improvement_positive_is_better": improvement,
        "activation_allowed": False,
        "reason": (
            "Candidate improves both metrics on the chronological holdout; "
            "separate rolling-origin calibration and regression checks remain mandatory."
            if passed else
            "Context challenger did not improve both Brier and log loss on holdout."
        ),
    }
