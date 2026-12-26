"""Context specialist analysts for pre-match football assessment.

Evidence scores are directional team advantages on a 0-100 scale. Confidence is
separate and is reduced by weak provenance, stale evidence, and unconfirmed
status. These scores are descriptive and must not be converted directly into
match probabilities without out-of-sample validation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Iterable, Mapping


@dataclass(frozen=True, slots=True)
class ContextEvidence:
    key: str
    score: float
    weight: float
    source_quality: float
    collected_at: datetime
    status: str = "observed"
    sample_size: int = 1
    source_name: str = ""

    def __post_init__(self) -> None:
        if not self.key.strip():
            raise ValueError("evidence key must not be empty")
        if not 0.0 <= self.score <= 100.0:
            raise ValueError("score must be between 0 and 100")
        if self.weight <= 0:
            raise ValueError("weight must be positive")
        if not 0.0 <= self.source_quality <= 1.0:
            raise ValueError("source_quality must be between 0 and 1")
        if self.collected_at.tzinfo is None or self.collected_at.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        if self.status not in {"confirmed", "probable", "reported", "observed"}:
            raise ValueError("unsupported evidence status")
        if self.sample_size < 0:
            raise ValueError("sample_size cannot be negative")


@dataclass(frozen=True, slots=True)
class ContextAnalystResult:
    analyst: str
    score: float | None
    confidence: float
    evidence_count: int
    coverage: float
    confirmed_count: int
    reported_count: int
    stale_count: int
    components: Mapping[str, float]
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


# Status is deliberately a confidence multiplier, never a score multiplier.
_STATUS_CONFIDENCE = {
    "confirmed": 1.0,
    "observed": 0.9,
    "probable": 0.65,
    "reported": 0.35,
}

# (component key, relative weight, freshness half-life in hours)
ANALYST_SPECS: Mapping[str, tuple[tuple[str, float, float], ...]] = {
    "availability": (
        ("availability_index", 0.65, 48.0),
        ("suspension_index", 0.35, 168.0),
    ),
    "lineup": (
        ("confirmed_starters", 0.60, 8.0),
        ("probable_starters", 0.25, 4.0),
        ("formation_stability", 0.15, 720.0),
    ),
    "player_impact": (
        ("key_player_contribution", 0.50, 168.0),
        ("squad_depth", 0.25, 720.0),
        ("player_form", 0.25, 168.0),
    ),
    "schedule_fatigue": (
        ("rest_advantage", 0.40, 48.0),
        ("congestion_load", 0.35, 72.0),
        ("travel_load", 0.25, 72.0),
    ),
    "head_to_head": (
        ("recent_h2h", 0.70, 2160.0),
        ("venue_h2h", 0.30, 4320.0),
    ),
    "tactical_matchup": (
        ("pressing_matchup", 0.30, 336.0),
        ("transition_matchup", 0.35, 336.0),
        ("set_piece_matchup", 0.35, 336.0),
    ),
}


def score_context_analyst(
    analyst: str,
    evidence: Iterable[ContextEvidence],
    *,
    as_of: datetime,
) -> ContextAnalystResult:
    """Aggregate one specialist's evidence as known at a pre-match cutoff."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if analyst not in ANALYST_SPECS:
        raise ValueError(f"unknown context analyst: {analyst}")

    cutoff = as_of.astimezone(timezone.utc)
    supplied = list(evidence)
    allowed = {key: (weight, half_life) for key, weight, half_life in ANALYST_SPECS[analyst]}
    latest: dict[str, ContextEvidence] = {}
    for item in supplied:
        if item.key not in allowed:
            continue
        timestamp = item.collected_at.astimezone(timezone.utc)
        if timestamp > cutoff:
            continue
        previous = latest.get(item.key)
        if previous is None or timestamp > previous.collected_at.astimezone(timezone.utc):
            latest[item.key] = item

    total_weight = sum(weight for weight, _ in allowed.values())
    available_weight = sum(allowed[key][0] for key in latest)
    if not latest:
        return ContextAnalystResult(
            analyst, None, 0.0, 0, 0.0, 0, 0, 0, {},
            ("Aucune preuve admissible avant le coup d'envoi",),
        )

    weighted_score = 0.0
    confidence_numerator = 0.0
    confirmed = reported = stale = 0
    components: dict[str, float] = {}
    notes: list[str] = []
    for key, item in latest.items():
        weight, half_life = allowed[key]
        age_hours = max(
            0.0,
            (cutoff - item.collected_at.astimezone(timezone.utc)).total_seconds() / 3600.0,
        )
        freshness = 0.5 ** (age_hours / half_life)
        status_factor = _STATUS_CONFIDENCE[item.status]
        sample_factor = min(1.0, item.sample_size / 5.0) if item.sample_size else 0.0
        evidence_confidence = item.source_quality * freshness * status_factor * sample_factor
        weighted_score += item.score * weight
        confidence_numerator += weight * evidence_confidence
        components[key] = round(item.score, 2)
        confirmed += int(item.status == "confirmed")
        reported += int(item.status == "reported")
        stale += int(freshness < 0.5)
        if item.status == "reported":
            notes.append(f"{key}: information rapportée, non confirmée")
        if item.source_quality < 0.5:
            notes.append(f"{key}: qualité de source faible")
        if freshness < 0.5:
            notes.append(f"{key}: information ancienne")
        if item.sample_size < 5:
            notes.append(f"{key}: échantillon limité ({item.sample_size})")

    coverage = available_weight / total_weight
    score = weighted_score / available_weight
    confidence = (confidence_numerator / available_weight) * coverage
    return ContextAnalystResult(
        analyst=analyst,
        score=round(score, 2),
        confidence=round(confidence, 3),
        evidence_count=len(latest),
        coverage=round(coverage, 3),
        confirmed_count=confirmed,
        reported_count=reported,
        stale_count=stale,
        components=components,
        notes=tuple(notes),
    )


def score_context_panel(
    evidence_by_analyst: Mapping[str, Iterable[ContextEvidence]],
    *,
    as_of: datetime,
) -> dict[str, ContextAnalystResult]:
    """Score all six context analysts without filling missing evidence."""
    return {
        name: score_context_analyst(name, evidence_by_analyst.get(name, ()), as_of=as_of)
        for name in ANALYST_SPECS
    }


def compare_context_panels(
    home: Mapping[str, ContextAnalystResult],
    away: Mapping[str, ContextAnalystResult],
) -> dict[str, float | None]:
    """Positive values favour the home team; negative values favour the away team."""
    return {
        name: (
            round(home[name].score - away[name].score, 2)
            if name in home and name in away
            and home[name].score is not None and away[name].score is not None
            else None
        )
        for name in ANALYST_SPECS
    }
