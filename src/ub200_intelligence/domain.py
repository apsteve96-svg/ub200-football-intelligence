"""Canonical domain contracts. Provider-specific payloads must be normalized here."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


def require_aware(value: datetime, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


class EvidenceStatus(StrEnum):
    CONFIRMED = "confirmed"
    REPORTED = "reported"
    RUMOUR = "rumour"
    DISPUTED = "disputed"
    RETRACTED = "retracted"
    UNKNOWN = "unknown"


class EvidenceType(StrEnum):
    INJURY = "injury"
    SUSPENSION = "suspension"
    RETURN = "return"
    LINEUP = "lineup"
    TEAM_NEWS = "team_news"
    STANDINGS = "standings"
    ODDS = "odds"
    STATISTIC = "statistic"


@dataclass(frozen=True, slots=True)
class Match:
    match_id: str
    competition_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime
    status: str = "scheduled"
    home_score: int | None = None
    away_score: int | None = None
    home_team_name: str | None = None
    away_team_name: str | None = None

    def __post_init__(self) -> None:
        require_aware(self.kickoff, "kickoff")
        if self.home_team_id == self.away_team_id:
            raise ValueError("A team cannot play against itself")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("Both scores must be present or both absent")
        if self.home_score is not None and min(self.home_score, self.away_score) < 0:
            raise ValueError("Scores cannot be negative")


@dataclass(frozen=True, slots=True)
class Evidence:
    evidence_id: str
    subject_id: str
    evidence_type: EvidenceType
    status: EvidenceStatus
    source_name: str
    source_url: str | None
    published_at: datetime | None
    retrieved_at: datetime
    valid_from: datetime | None = None
    confidence: float | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_aware(self.retrieved_at, "retrieved_at")
        for name in ("published_at", "valid_from"):
            value = getattr(self, name)
            if value is not None:
                require_aware(value, name)
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if not self.source_name.strip():
            raise ValueError("source_name is required")
        if self.retrieved_at > datetime.now(timezone.utc):
            raise ValueError("retrieved_at cannot be in the future")


@dataclass(frozen=True, slots=True)
class OddsQuote:
    match_id: str
    bookmaker: str
    market: str
    selection: str
    decimal_odds: float
    captured_at: datetime
    provider_event_id: str | None = None

    def __post_init__(self) -> None:
        require_aware(self.captured_at, "captured_at")
        if self.decimal_odds <= 1.0:
            raise ValueError("decimal_odds must be greater than 1")
