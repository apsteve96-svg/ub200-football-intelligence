"""Evidence-driven, chronological specialist weighting and consensus evaluation.

The module learns weights only from historical, pre-match, out-of-sample
probability forecasts. Descriptive 0-100 analyst scores must first be mapped
to calibrated market probabilities by a separately validated model.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import log
from typing import Iterable, Mapping, Sequence

OUTCOMES = ("H", "D", "A")
_EPS = 1e-12


@dataclass(frozen=True, slots=True)
class AnalystForecast:
    fixture_id: str
    kickoff: datetime
    issued_at: datetime
    analyst: str
    probabilities: tuple[float, float, float]
    outcome: str

    def __post_init__(self) -> None:
        if not self.fixture_id or not self.analyst:
            raise ValueError("fixture_id and analyst are required")
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("kickoff must be timezone-aware")
        if self.issued_at.tzinfo is None or self.issued_at.utcoffset() is None:
            raise ValueError("issued_at must be timezone-aware")
        if self.issued_at.astimezone(timezone.utc) >= self.kickoff.astimezone(timezone.utc):
            raise ValueError("forecast must be issued before kickoff")
        if self.outcome not in OUTCOMES:
            raise ValueError("outcome must be H, D, or A")
        if len(self.probabilities) != 3 or any(p < 0 or p > 1 for p in self.probabilities):
            raise ValueError("probabilities must be three values in [0, 1]")
        if abs(sum(self.probabilities) - 1.0) > 1e-6:
            raise ValueError("probabilities must sum to 1")


@dataclass(frozen=True, slots=True)
class AnalystReliability:
    analyst: str
    observations: int
    coverage: float
    brier: float
    log_loss: float
    weight: float
    confidence: float
    score_0_100: float


@dataclass(frozen=True, slots=True)
class ConsensusResult:
    status: str
    weights: Mapping[str, float]
    analysts: Mapping[str, AnalystReliability]
    validation_fixtures: int
    consensus_brier: float | None
    consensus_log_loss: float | None
    disagreement: float | None
    confidence: float
    probabilities: tuple[float, float, float] | None
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def _loss(probabilities: Sequence[float], outcome: str) -> tuple[float, float]:
    target = OUTCOMES.index(outcome)
    brier = sum((p - (1.0 if i == target else 0.0)) ** 2 for i, p in enumerate(probabilities))
    return brier, -log(max(_EPS, probabilities[target]))


def _normalize(values: Mapping[str, float]) -> dict[str, float]:
    clipped = {key: max(0.0, value) for key, value in values.items()}
    total = sum(clipped.values())
    if total <= 0:
        return {key: 1.0 / len(clipped) for key in clipped} if clipped else {}
    return {key: value / total for key, value in clipped.items()}


def _joined(records: Iterable[AnalystForecast]) -> tuple[list[str], dict[str, dict[str, AnalystForecast]]]:
    joined: dict[str, dict[str, AnalystForecast]] = {}
    for record in records:
        fixture = joined.setdefault(record.fixture_id, {})
        if fixture and any(row.outcome != record.outcome for row in fixture.values()):
            raise ValueError(f"inconsistent outcomes for fixture {record.fixture_id}")
        if record.analyst in fixture:
            raise ValueError(f"duplicate forecast for {record.fixture_id}/{record.analyst}")
        fixture[record.analyst] = record
    analysts = sorted({name for fixture in joined.values() for name in fixture})
    return analysts, joined


def _mixture(
    fixture: Mapping[str, AnalystForecast], weights: Mapping[str, float]
) -> tuple[float, float, float] | None:
    available = {name: weight for name, weight in weights.items() if name in fixture}
    effective = _normalize(available)
    if not effective:
        return None
    return tuple(
        sum(effective[name] * fixture[name].probabilities[i] for name in effective)
        for i in range(3)
    )


def _fit_weights(
    fixtures: Sequence[Mapping[str, AnalystForecast]],
    analysts: Sequence[str],
    *,
    iterations: int = 1800,
    learning_rate: float = 0.08,
) -> dict[str, float]:
    """Projected-gradient fit of simplex weights against multiclass log loss."""
    weights = [1.0 / len(analysts)] * len(analysts)
    for step in range(iterations):
        gradients = [0.0] * len(analysts)
        used = 0
        for fixture in fixtures:
            names = [name for name in analysts if name in fixture]
            if not names:
                continue
            local = _normalize({name: weights[analysts.index(name)] for name in names})
            prediction = [
                sum(local[name] * fixture[name].probabilities[i] for name in names)
                for i in range(3)
            ]
            target = OUTCOMES.index(fixture[names[0]].outcome)
            denominator = max(_EPS, prediction[target])
            local_total = sum(weights[analysts.index(name)] for name in names)
            for name in names:
                index = analysts.index(name)
                gradients[index] += -(fixture[name].probabilities[target] - prediction[target]) / (denominator * max(_EPS, local_total))
            used += 1
        if not used:
            break
        rate = learning_rate / (1.0 + step / 300.0)
        raw = [weights[i] - rate * gradients[i] / used for i in range(len(analysts))]
        # Euclidean projection onto the probability simplex.
        ordered = sorted(raw, reverse=True)
        cumulative = 0.0
        rho = 0
        for index, value in enumerate(ordered, start=1):
            cumulative += value
            if value - (cumulative - 1.0) / index > 0:
                rho = index
        theta = (sum(ordered[:rho]) - 1.0) / rho if rho else 0.0
        weights = [max(0.0, value - theta) for value in raw]
    return _normalize(dict(zip(analysts, weights)))


def fit_analyst_consensus(
    forecasts: Iterable[AnalystForecast],
    *,
    minimum_fixtures: int = 200,
    minimum_validation_fixtures: int = 200,
    minimum_analyst_coverage: float = 0.60,
    validation_fraction: float = 0.30,
) -> ConsensusResult:
    """Fit weights on older fixtures and report metrics only on later fixtures.

    No fitted weight is returned as production-ready unless there are enough
    chronological observations and the validation split is non-empty.
    """
    if minimum_fixtures < 20 or minimum_validation_fixtures < 20:
        raise ValueError("training and validation minimums must be at least 20")
    if not 0.1 <= validation_fraction <= 0.5:
        raise ValueError("validation_fraction must be between 0.1 and 0.5")
    analysts, joined = _joined(forecasts)
    ordered = sorted(
        joined.values(),
        key=lambda fixture: min(row.kickoff.astimezone(timezone.utc) for row in fixture.values()),
    )
    total = len(ordered)
    coverage = {
        name: sum(name in fixture for fixture in ordered) / total if total else 0.0
        for name in analysts
    }
    eligible = [name for name in analysts if coverage[name] >= minimum_analyst_coverage]
    notes: list[str] = []
    if total < minimum_fixtures or len(eligible) < 2:
        return ConsensusResult(
            "insufficient_evidence", {}, {}, 0, None, None, None, 0.0, None,
            (f"Il faut au moins {minimum_fixtures} matches et deux analystes suffisamment couverts.",),
        )

    # Keep only fixtures with at least two eligible analyst forecasts.
    usable = [fixture for fixture in ordered if sum(name in fixture for name in eligible) >= 2]
    if len(usable) < minimum_fixtures:
        return ConsensusResult(
            "insufficient_evidence", {}, {}, 0, None, None, None, 0.0, None,
            ("Couverture conjointe insuffisante pour comparer les analystes.",),
        )
    split = int(len(usable) * (1.0 - validation_fraction))
    train, validation = usable[:split], usable[split:]
    if not train or not validation:
        return ConsensusResult(
            "insufficient_evidence", {}, {}, 0, None, None, None, 0.0, None,
            ("Séparation chronologique impossible.",),
        )

    weights = _fit_weights(train, eligible)
    predictions: list[tuple[Mapping[str, AnalystForecast], tuple[float, float, float]]] = []
    for fixture in validation:
        prediction = _mixture(fixture, weights)
        if prediction is not None:
            predictions.append((fixture, prediction))
    if len(predictions) < minimum_validation_fixtures:
        return ConsensusResult(
            "insufficient_validation_evidence", {}, {}, len(predictions), None, None, None, 0.0, None,
            (f"Validation chronologique insuffisante : {len(predictions)} matchs observés, {minimum_validation_fixtures} requis.",),
        )
    if not predictions:
        return ConsensusResult(
            "insufficient_evidence", {}, {}, 0, None, None, None, 0.0, None,
            ("Aucune prévision commune sur la période de validation.",),
        )

    briers: list[float] = []
    log_losses: list[float] = []
    disagreements: list[float] = []
    analyst_metrics: dict[str, AnalystReliability] = {}
    for fixture, prediction in predictions:
        outcome = next(iter(fixture.values())).outcome
        brier, loss = _loss(prediction, outcome)
        briers.append(brier)
        log_losses.append(loss)
        present = [name for name in eligible if name in fixture]
        # Mean total-variation distance to the consensus; 0 = full agreement.
        disagreements.append(sum(
            0.5 * sum(abs(fixture[name].probabilities[i] - prediction[i]) for i in range(3))
            for name in present
        ) / max(1, len(present)))

    for name in eligible:
        rows = [fixture[name] for fixture, _ in predictions if name in fixture]
        if not rows:
            continue
        metric_pairs = [_loss(row.probabilities, row.outcome) for row in rows]
        mean_brier = sum(pair[0] for pair in metric_pairs) / len(metric_pairs)
        mean_log = sum(pair[1] for pair in metric_pairs) / len(metric_pairs)
        sample_factor = min(1.0, len(rows) / minimum_fixtures)
        calibration_factor = max(0.0, min(1.0, 1.0 - mean_brier / 2.0))
        confidence = sample_factor * coverage[name] * calibration_factor
        analyst_metrics[name] = AnalystReliability(
            analyst=name, observations=len(rows), coverage=round(coverage[name], 3),
            brier=round(mean_brier, 5), log_loss=round(mean_log, 5),
            weight=round(weights.get(name, 0.0), 5), confidence=round(confidence, 3),
            score_0_100=round(max(0.0, 100.0 * (1.0 - mean_brier / 2.0)), 2),
        )

    mean_disagreement = sum(disagreements) / len(disagreements)
    agreement_factor = max(0.0, 1.0 - mean_disagreement)
    validation_factor = min(1.0, len(predictions) / minimum_fixtures)
    confidence = validation_factor * agreement_factor * max(
        0.0, min(1.0, 1.0 - (sum(briers) / len(briers)) / 2.0)
    )
    notes.append("Poids appris sur la période ancienne; métriques calculées sur la période future.")
    notes.append("La confiance combine volume OOS, qualité probabiliste et accord des analystes.")
    return ConsensusResult(
        status="validated_candidate",
        weights={key: round(value, 5) for key, value in weights.items()},
        analysts=analyst_metrics,
        validation_fixtures=len(predictions),
        consensus_brier=round(sum(briers) / len(briers), 5),
        consensus_log_loss=round(sum(log_losses) / len(log_losses), 5),
        disagreement=round(mean_disagreement, 5),
        confidence=round(confidence, 3),
        probabilities=None,
        notes=tuple(notes),
    )
