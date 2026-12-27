"""Experimental leakage-safe multifactor expected-goals challenger.

This model is deliberately separate from production. It learns coefficients from
completed advanced-stat matches strictly before the prediction cutoff. Training
rows with incomplete feature coverage are excluded rather than zero-imputed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from .advanced_features import AdvancedMatch, TeamProfile, recent_team_profile


# Fixed scale factors keep the ridge system numerically well-conditioned.
_SCALES = (2.0, 2.0, 15.0, 6.0, 3.0, 6.0)
_MIN_COVERAGE = 5
_MIN_TRAINING_ROWS = 30
_RIDGE = 0.25


@dataclass(frozen=True, slots=True)
class ChallengerPrediction:
    expected_goals_home: float
    expected_goals_away: float
    training_rows: int
    home_feature_coverage: int
    away_feature_coverage: int


_FACTOR_FEATURES = {
    "xg": (("xg_per_match", "xga_per_match"), ("xg_coverage", "xg_coverage"), (2.0, 2.0)),
    "shots": (("shots_per_match", "shots_per_match"), ("shots_coverage", "shots_coverage"), (15.0, 15.0)),
    "shots_on_target": (("shots_on_target_per_match", "shots_on_target_per_match"), ("shots_on_target_coverage", "shots_on_target_coverage"), (6.0, 6.0)),
    "big_chances": (("big_chances_per_match", "big_chances_per_match"), ("big_chances_coverage", "big_chances_coverage"), (3.0, 3.0)),
    "corners": (("corners_for_per_match", "corners_for_per_match"), ("corners_coverage", "corners_coverage"), (6.0, 6.0)),
    "fouls": (("fouls_per_match", "fouls_per_match"), ("fouls_coverage", "fouls_coverage"), (15.0, 15.0)),
    "cards": (("yellow_cards_per_match", "yellow_cards_per_match"), ("yellow_cards_coverage", "yellow_cards_coverage"), (3.0, 3.0)),
    "dangerous_attacks": (("dangerous_attacks_per_match", "dangerous_attacks_per_match"), ("dangerous_attacks_coverage", "dangerous_attacks_coverage"), (50.0, 50.0)),
}


def _factor_spec(factor: str):
    if factor == "combined":
        return (
            ("xg_per_match", "xga_per_match", "shots_per_match",
             "shots_on_target_per_match", "big_chances_per_match",
             "corners_for_per_match"),
            ("xg_coverage", "xg_coverage", "shots_coverage",
             "shots_on_target_coverage", "big_chances_coverage",
             "corners_coverage"),
            _SCALES,
        )
    if factor not in _FACTOR_FEATURES:
        raise ValueError(f"unknown challenger factor: {factor}")
    return _FACTOR_FEATURES[factor]


def _features(
    own: TeamProfile, opponent: TeamProfile, *, factor: str = "combined",
) -> tuple[float, ...] | None:
    fields, coverage_fields, scales = _factor_spec(factor)
    values = tuple(
        getattr(own if index % 2 == 0 else opponent, field)
        for index, field in enumerate(fields)
    )
    coverage = tuple(
        getattr(own if index % 2 == 0 else opponent, field)
        for index, field in enumerate(coverage_fields)
    )
    if any(value is None for value in values):
        return None
    if any(count < _MIN_COVERAGE for count in coverage):
        return None
    return (1.0, *(float(value) / scale for value, scale in zip(values, scales)))


def _feature_coverage(
    own: TeamProfile, opponent: TeamProfile, *, factor: str,
) -> int:
    _fields, coverage_fields, _scales = _factor_spec(factor)
    values = [
        getattr(own if index % 2 == 0 else opponent, field)
        for index, field in enumerate(coverage_fields)
    ]
    return min(values) if values else 0


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Solve a small positive-definite linear system by pivoted elimination."""
    n = len(vector)
    rows = [list(matrix[i]) + [vector[i]] for i in range(n)]
    for column in range(n):
        pivot = max(range(column, n), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) < 1e-12:
            raise ValueError("multifactor training matrix is singular")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        divisor = rows[column][column]
        rows[column] = [value / divisor for value in rows[column]]
        for row in range(n):
            if row == column:
                continue
            factor = rows[row][column]
            if factor:
                rows[row] = [
                    value - factor * pivot_value
                    for value, pivot_value in zip(rows[row], rows[column])
                ]
    return [rows[i][-1] for i in range(n)]


def _fit_sufficient(
    gram: list[list[float]], target: list[float],
) -> tuple[float, ...]:
    regularized = [row[:] for row in gram]
    for index in range(1, len(target)):
        regularized[index][index] += _RIDGE
    return tuple(_solve(regularized, target))


def _fit(rows: list[tuple[tuple[float, ...], float]]) -> tuple[float, ...]:
    width = len(rows[0][0])
    gram = [[0.0] * width for _ in range(width)]
    target = [0.0] * width
    for features, outcome in rows:
        for i, left in enumerate(features):
            target[i] += left * outcome
            for j, right in enumerate(features):
                gram[i][j] += left * right
    return _fit_sufficient(gram, target)


def _accumulate(
    gram: list[list[float]], target: list[float],
    features: tuple[float, ...], outcome: float,
) -> None:
    for i, left in enumerate(features):
        target[i] += left * outcome
        for j, right in enumerate(features):
            gram[i][j] += left * right

def _predict(coefficients: tuple[float, ...], features: tuple[float, ...]) -> float:
    value = sum(weight * feature for weight, feature in zip(coefficients, features))
    return min(4.5, max(0.15, value))


def fit_multifactor_challenger(
    history: Iterable[AdvancedMatch],
    *,
    home_team_id: str,
    away_team_id: str,
    before: datetime,
    competition_id: str,
    limit: int = 10,
    factor: str = "combined",
) -> ChallengerPrediction | None:
    """Fit on earlier advanced matches and predict one fixture; return None if sparse.

    Every training match is itself featurized from matches before its kickoff.
    The target fixture and all same-time/future rows are excluded. The same
    complete-feature gate applies to training and target profiles.
    """
    if before.tzinfo is None or before.utcoffset() is None:
        raise ValueError("before must be timezone-aware")
    if home_team_id == away_team_id:
        raise ValueError("home and away teams must differ")
    cutoff = before.astimezone(timezone.utc)
    rows = sorted(
        (row for row in history
         if row.competition_id in {competition_id, f"11footy:{competition_id}"}
         and row.kickoff.astimezone(timezone.utc) < cutoff),
        key=lambda row: row.kickoff,
    )
    home_training: list[tuple[tuple[float, ...], float]] = []
    away_training: list[tuple[tuple[float, ...], float]] = []
    team_history: dict[str, list[AdvancedMatch]] = {}
    cursor = 0
    while cursor < len(rows):
        kickoff = rows[cursor].kickoff.astimezone(timezone.utc)
        end = cursor + 1
        while (
            end < len(rows)
            and rows[end].kickoff.astimezone(timezone.utc) == kickoff
        ):
            end += 1
        group = rows[cursor:end]
        group_features: list[
            tuple[AdvancedMatch, tuple[float, ...] | None, tuple[float, ...] | None]
        ] = []
        for target in group:
            home_profile = recent_team_profile(
                team_history.get(target.home_team_id, [])[-limit:],
                team_id=target.home_team_id, before=target.kickoff, limit=limit,
            )
            away_profile = recent_team_profile(
                team_history.get(target.away_team_id, [])[-limit:],
                team_id=target.away_team_id, before=target.kickoff, limit=limit,
            )
            home_features = _features(home_profile, away_profile, factor=factor)
            away_features = _features(away_profile, home_profile, factor=factor)
            group_features.append((target, home_features, away_features))
        for target, home_features, away_features in group_features:
            if home_features is not None and away_features is not None:
                home_training.append((home_features, float(target.home_goals)))
                away_training.append((away_features, float(target.away_goals)))
        for item in group:
            team_history.setdefault(item.home_team_id, []).append(item)
            team_history.setdefault(item.away_team_id, []).append(item)
        cursor = end

    if len(home_training) < _MIN_TRAINING_ROWS:
        return None

    home_coefficients = _fit(home_training)
    away_coefficients = _fit(away_training)
    home_profile = recent_team_profile(
        team_history.get(home_team_id, [])[-limit:],
        team_id=home_team_id, before=cutoff, limit=limit,
    )
    away_profile = recent_team_profile(
        team_history.get(away_team_id, [])[-limit:],
        team_id=away_team_id, before=cutoff, limit=limit,
    )
    home_features = _features(home_profile, away_profile, factor=factor)
    away_features = _features(away_profile, home_profile, factor=factor)
    if home_features is None or away_features is None:
        return None
    return ChallengerPrediction(
        expected_goals_home=_predict(home_coefficients, home_features),
        expected_goals_away=_predict(away_coefficients, away_features),
        training_rows=len(home_training),
        home_feature_coverage=_feature_coverage(
            home_profile, away_profile, factor=factor,
        ),
        away_feature_coverage=_feature_coverage(
            away_profile, home_profile, factor=factor,
        ),
    )

@dataclass(frozen=True, slots=True)
class RollingChallengerRow:
    match: AdvancedMatch
    prediction: ChallengerPrediction


def rolling_challenger_predictions(
    history: Iterable[AdvancedMatch],
    *,
    competition_id: str,
    limit: int = 10,
    factor: str = "combined",
) -> list[RollingChallengerRow]:
    """Generate chronological challenger predictions without recomputing old features.

    Matches sharing a kickoff timestamp are predicted from the same prior prefix;
    none of them can train another prediction at that timestamp. A fixture enters
    the training set only after its prediction has been generated.
    """
    rows = sorted(
        (
            row for row in history
            if row.competition_id in {
                competition_id, f"11footy:{competition_id}"
            }
        ),
        key=lambda row: row.kickoff.astimezone(timezone.utc),
    )
    team_history: dict[str, list[AdvancedMatch]] = {}
    width = len(_factor_spec(factor)[2]) + 1
    home_gram = [[0.0] * width for _ in range(width)]
    away_gram = [[0.0] * width for _ in range(width)]
    home_target = [0.0] * width
    away_target = [0.0] * width
    training_rows = 0
    predictions: list[RollingChallengerRow] = []
    cursor = 0

    while cursor < len(rows):
        kickoff = rows[cursor].kickoff.astimezone(timezone.utc)
        end = cursor + 1
        while (
            end < len(rows)
            and rows[end].kickoff.astimezone(timezone.utc) == kickoff
        ):
            end += 1
        group = rows[cursor:end]

        # Predict every fixture at this timestamp using only strictly earlier data.
        coefficients = None
        if training_rows >= _MIN_TRAINING_ROWS:
            coefficients = (
                _fit_sufficient(home_gram, home_target),
                _fit_sufficient(away_gram, away_target),
            )
        current_features: list[
            tuple[AdvancedMatch, tuple[float, ...] | None, tuple[float, ...] | None]
        ] = []
        for target in group:
            home_profile = recent_team_profile(
                team_history.get(target.home_team_id, [])[-limit:],
                team_id=target.home_team_id, before=target.kickoff, limit=limit,
            )
            away_profile = recent_team_profile(
                team_history.get(target.away_team_id, [])[-limit:],
                team_id=target.away_team_id, before=target.kickoff, limit=limit,
            )
            home_features = _features(home_profile, away_profile, factor=factor)
            away_features = _features(away_profile, home_profile, factor=factor)
            current_features.append((target, home_features, away_features))
            if coefficients is not None and home_features is not None and away_features is not None:
                predictions.append(RollingChallengerRow(
                    match=target,
                    prediction=ChallengerPrediction(
                        expected_goals_home=_predict(coefficients[0], home_features),
                        expected_goals_away=_predict(coefficients[1], away_features),
                        training_rows=training_rows,
                        home_feature_coverage=_feature_coverage(
                            home_profile, away_profile, factor=factor,
                        ),
                        away_feature_coverage=_feature_coverage(
                            away_profile, home_profile, factor=factor,
                        ),
                    ),
                ))

        # Add the current timestamp's matches only after all predictions are made.
        for target, home_features, away_features in current_features:
            if home_features is not None and away_features is not None:
                _accumulate(home_gram, home_target, home_features, float(target.home_goals))
                _accumulate(away_gram, away_target, away_features, float(target.away_goals))
                training_rows += 1
        for item in group:
            team_history.setdefault(item.home_team_id, []).append(item)
            team_history.setdefault(item.away_team_id, []).append(item)
        cursor = end

    return predictions
