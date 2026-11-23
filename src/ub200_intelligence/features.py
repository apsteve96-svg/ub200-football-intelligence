"""Leakage-safe team form and attack/defence feature calculations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp
from typing import Iterable


@dataclass(frozen=True, slots=True)
class HistoricalMatch:
    kickoff: datetime
    home_team_id: str
    away_team_id: str
    home_goals: int
    away_goals: int
    competition_id: str

    def __post_init__(self) -> None:
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("kickoff must be timezone-aware")
        if min(self.home_goals, self.away_goals) < 0:
            raise ValueError("goals cannot be negative")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home and away team must differ")


@dataclass(frozen=True, slots=True)
class TeamRates:
    matches: int
    goals_for_per_match: float
    goals_against_per_match: float
    weighted_goals_for: float
    weighted_goals_against: float


def team_rates(
    matches: Iterable[HistoricalMatch],
    *,
    team_id: str,
    before: datetime,
    venue: str | None = None,
    half_life_days: float = 180.0,
    shrinkage_matches: float = 5.0,
    prior_for: float = 1.35,
    prior_against: float = 1.35,
) -> TeamRates:
    """Calculate exponentially weighted rates using finished matches strictly before kickoff.

    Venue is None, 'home', or 'away'. Shrinkage pulls small samples toward
    caller-supplied competition priors; the caller must estimate priors from
    training data available before the target fixture.
    """
    if before.tzinfo is None or before.utcoffset() is None:
        raise ValueError("before must be timezone-aware")
    if venue not in (None, "home", "away"):
        raise ValueError("venue must be None, 'home', or 'away'")
    if half_life_days <= 0 or shrinkage_matches < 0:
        raise ValueError("half_life_days must be positive and shrinkage non-negative")
    if prior_for < 0 or prior_against < 0:
        raise ValueError("priors cannot be negative")

    now = before.astimezone(timezone.utc)
    rows: list[tuple[float, int, int]] = []
    for match in matches:
        kickoff = match.kickoff.astimezone(timezone.utc)
        if kickoff >= now:
            continue
        is_home = match.home_team_id == team_id
        is_away = match.away_team_id == team_id
        if not (is_home or is_away):
            continue
        if venue == "home" and not is_home:
            continue
        if venue == "away" and not is_away:
            continue
        gf, ga = (match.home_goals, match.away_goals) if is_home else (match.away_goals, match.home_goals)
        age_days = (now - kickoff).total_seconds() / 86400.0
        weight = exp(-0.6931471805599453 * age_days / half_life_days)
        rows.append((weight, gf, ga))

    if not rows:
        return TeamRates(0, prior_for, prior_against, prior_for, prior_against)

    weight_sum = sum(row[0] for row in rows)
    weighted_for = sum(w * gf for w, gf, _ in rows) / weight_sum
    weighted_against = sum(w * ga for w, _, ga in rows) / weight_sum
    effective_n = weight_sum
    denominator = effective_n + shrinkage_matches
    shrunk_for = (weighted_for * effective_n + prior_for * shrinkage_matches) / denominator if denominator else prior_for
    shrunk_against = (weighted_against * effective_n + prior_against * shrinkage_matches) / denominator if denominator else prior_against
    return TeamRates(len(rows), shrunk_for, shrunk_against, weighted_for, weighted_against)
