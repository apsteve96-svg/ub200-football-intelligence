"""Leakage-safe H2H, recent-form and advanced match-stat profiles.

Provider payloads must be normalized into AdvancedMatch before this module is used.
Missing metrics remain missing; no provider gaps are imputed as zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import mean
from typing import Iterable


@dataclass(frozen=True, slots=True)
class AdvancedMatch:
    kickoff: datetime
    home_team_id: str
    away_team_id: str
    home_goals: int
    away_goals: int
    competition_id: str
    home_xg: float | None = None
    away_xg: float | None = None
    home_shots: int | None = None
    away_shots: int | None = None
    home_shots_on_target: int | None = None
    away_shots_on_target: int | None = None
    home_big_chances: int | None = None
    away_big_chances: int | None = None
    home_corners: int | None = None
    away_corners: int | None = None
    home_fouls: int | None = None
    away_fouls: int | None = None
    home_yellow_cards: int | None = None
    away_yellow_cards: int | None = None
    home_red_cards: int | None = None
    away_red_cards: int | None = None
    home_dangerous_attacks: int | None = None
    away_dangerous_attacks: int | None = None
    home_goal_minutes: tuple[int, ...] = ()
    away_goal_minutes: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("kickoff must be timezone-aware")
        if self.home_team_id == self.away_team_id:
            raise ValueError("home and away teams must differ")
        if min(self.home_goals, self.away_goals) < 0:
            raise ValueError("goals cannot be negative")
        for minute in (*self.home_goal_minutes, *self.away_goal_minutes):
            if not 1 <= minute <= 130:
                raise ValueError("goal minutes must be between 1 and 130")
        for name in (
            "home_xg", "away_xg", "home_shots", "away_shots",
            "home_shots_on_target", "away_shots_on_target",
            "home_big_chances", "away_big_chances", "home_corners",
            "away_corners", "home_fouls", "away_fouls",
            "home_yellow_cards", "away_yellow_cards", "home_red_cards",
            "away_red_cards", "home_dangerous_attacks", "away_dangerous_attacks",
        ):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} cannot be negative")


@dataclass(frozen=True, slots=True)
class TeamProfile:
    matches: int
    wins: int
    draws: int
    losses: int
    goals_for: int
    goals_against: int
    goals_for_per_match: float
    goals_against_per_match: float
    clean_sheets: int
    btts_matches: int
    over_25_matches: int
    xg_per_match: float | None
    xga_per_match: float | None
    xg_coverage: int
    shots_coverage: int
    shots_on_target_coverage: int
    big_chances_coverage: int
    corners_coverage: int
    fouls_coverage: int
    yellow_cards_coverage: int
    red_cards_coverage: int
    dangerous_attacks_coverage: int
    shots_per_match: float | None
    shots_on_target_per_match: float | None
    big_chances_per_match: float | None
    corners_for_per_match: float | None
    corners_against_per_match: float | None
    fouls_per_match: float | None
    yellow_cards_per_match: float | None
    red_cards_per_match: float | None
    dangerous_attacks_per_match: float | None
    first_goal_minute_average: float | None
    first_goal_coverage: int
    goals_before_15: int
    goals_before_30: int
    goals_before_45: int
    goals_after_60: int
    goal_timing_coverage: int


@dataclass(frozen=True, slots=True)
class HeadToHeadProfile:
    matches: int
    home_team_wins: int
    draws: int
    away_team_wins: int
    home_team_goals: int
    away_team_goals: int
    average_total_goals: float | None
    home_team_home_matches: int
    home_team_home_wins: int
    away_team_home_matches: int
    away_team_home_wins: int


def _team_side(match: AdvancedMatch, team_id: str) -> tuple[str, int, int]:
    if match.home_team_id == team_id:
        return "home", match.home_goals, match.away_goals
    if match.away_team_id == team_id:
        return "away", match.away_goals, match.home_goals
    raise ValueError("team does not participate in match")


def _average(values: list[float | int]) -> float | None:
    return float(mean(values)) if values else None


def recent_team_profile(
    matches: Iterable[AdvancedMatch], *, team_id: str, before: datetime,
    limit: int = 10, venue: str | None = None,
) -> TeamProfile:
    """Profile the latest N finished matches strictly before the target kickoff."""
    if before.tzinfo is None or before.utcoffset() is None:
        raise ValueError("before must be timezone-aware")
    if limit < 1:
        raise ValueError("limit must be positive")
    if venue not in (None, "home", "away"):
        raise ValueError("venue must be None, 'home', or 'away'")
    cutoff = before.astimezone(timezone.utc)
    rows = []
    for match in matches:
        if match.kickoff.astimezone(timezone.utc) >= cutoff:
            continue
        if team_id not in (match.home_team_id, match.away_team_id):
            continue
        if venue == "home" and match.home_team_id != team_id:
            continue
        if venue == "away" and match.away_team_id != team_id:
            continue
        rows.append(match)
    rows = sorted(rows, key=lambda item: item.kickoff, reverse=True)[:limit]

    gf = ga = wins = draws = losses = clean = btts = over25 = 0
    xg: list[float] = []
    xga: list[float] = []
    paired_xg_coverage = 0
    shots: list[int] = []
    sot: list[int] = []
    chances: list[int] = []
    corners_for: list[int] = []
    corners_against: list[int] = []
    corners_coverage = 0
    fouls: list[int] = []
    yellows: list[int] = []
    reds: list[int] = []
    dangerous: list[int] = []
    first_goals: list[int] = []
    before15 = before30 = before45 = after60 = timing_coverage = 0

    for match in rows:
        side, scored, conceded = _team_side(match, team_id)
        gf += scored
        ga += conceded
        wins += int(scored > conceded)
        draws += int(scored == conceded)
        losses += int(scored < conceded)
        clean += int(conceded == 0)
        btts += int(match.home_goals > 0 and match.away_goals > 0)
        over25 += int(match.home_goals + match.away_goals >= 3)
        prefix = "home" if side == "home" else "away"
        opponent = "away" if side == "home" else "home"

        def add_if_present(target: list, field: str) -> None:
            value = getattr(match, field)
            if value is not None:
                target.append(value)

        own_xg = getattr(match, f"{prefix}_xg")
        opponent_xg = getattr(match, f"{opponent}_xg")
        if own_xg is not None:
            xg.append(own_xg)
        if opponent_xg is not None:
            xga.append(opponent_xg)
        if own_xg is not None and opponent_xg is not None:
            paired_xg_coverage += 1
        add_if_present(shots, f"{prefix}_shots")
        add_if_present(sot, f"{prefix}_shots_on_target")
        add_if_present(chances, f"{prefix}_big_chances")
        own_corners = getattr(match, f"{prefix}_corners")
        opponent_corners = getattr(match, f"{opponent}_corners")
        if own_corners is not None:
            corners_for.append(own_corners)
        if opponent_corners is not None:
            corners_against.append(opponent_corners)
        if own_corners is not None and opponent_corners is not None:
            corners_coverage += 1
        add_if_present(fouls, f"{prefix}_fouls")
        add_if_present(yellows, f"{prefix}_yellow_cards")
        add_if_present(reds, f"{prefix}_red_cards")
        add_if_present(dangerous, f"{prefix}_dangerous_attacks")

        own_minutes = match.home_goal_minutes if side == "home" else match.away_goal_minutes
        all_minutes = (*match.home_goal_minutes, *match.away_goal_minutes)
        if all_minutes:
            first_goals.append(min(all_minutes))
        if own_minutes:
            timing_coverage += 1
            before15 += sum(minute < 15 for minute in own_minutes)
            before30 += sum(minute < 30 for minute in own_minutes)
            before45 += sum(minute <= 45 for minute in own_minutes)
            after60 += sum(minute > 60 for minute in own_minutes)

    count = len(rows)
    divisor = float(count) if count else 1.0
    return TeamProfile(
        matches=count, wins=wins, draws=draws, losses=losses,
        goals_for=gf, goals_against=ga,
        goals_for_per_match=gf / divisor, goals_against_per_match=ga / divisor,
        clean_sheets=clean, btts_matches=btts, over_25_matches=over25,
        xg_per_match=_average(xg), xga_per_match=_average(xga),
        # Count only matches with both teams' xG observed; independent partial
        # counts can otherwise overstate the number of fully covered matches.
        xg_coverage=paired_xg_coverage,
        shots_coverage=len(shots),
        shots_on_target_coverage=len(sot),
        big_chances_coverage=len(chances),
        corners_coverage=corners_coverage,
        fouls_coverage=len(fouls),
        yellow_cards_coverage=len(yellows),
        red_cards_coverage=len(reds),
        dangerous_attacks_coverage=len(dangerous),
        shots_per_match=_average(shots), shots_on_target_per_match=_average(sot),
        big_chances_per_match=_average(chances),
        corners_for_per_match=_average(corners_for),
        corners_against_per_match=_average(corners_against),
        fouls_per_match=_average(fouls), yellow_cards_per_match=_average(yellows),
        red_cards_per_match=_average(reds), dangerous_attacks_per_match=_average(dangerous),
        first_goal_minute_average=_average(first_goals), first_goal_coverage=len(first_goals),
        goals_before_15=before15, goals_before_30=before30, goals_before_45=before45,
        goals_after_60=after60, goal_timing_coverage=timing_coverage,
    )


def head_to_head_profile(
    matches: Iterable[AdvancedMatch], *, home_team_id: str, away_team_id: str,
    before: datetime, limit: int = 10,
) -> HeadToHeadProfile:
    """Return the latest direct meetings from the upcoming home team's view."""
    if before.tzinfo is None or before.utcoffset() is None:
        raise ValueError("before must be timezone-aware")
    if limit < 1:
        raise ValueError("limit must be positive")
    cutoff = before.astimezone(timezone.utc)
    rows = [
        match for match in matches
        if match.kickoff.astimezone(timezone.utc) < cutoff
        and {match.home_team_id, match.away_team_id} == {home_team_id, away_team_id}
    ]
    rows = sorted(rows, key=lambda item: item.kickoff, reverse=True)[:limit]
    wins = draws = losses = home_goals = away_goals = 0
    home_venue = home_venue_wins = away_venue = away_venue_wins = 0
    total_goals = []
    for match in rows:
        side, scored, conceded = _team_side(match, home_team_id)
        home_goals += scored
        away_goals += conceded
        total_goals.append(scored + conceded)
        wins += int(scored > conceded)
        draws += int(scored == conceded)
        losses += int(scored < conceded)
        if side == "home":
            home_venue += 1
            home_venue_wins += int(scored > conceded)
        else:
            away_venue += 1
            away_venue_wins += int(scored > conceded)
    return HeadToHeadProfile(
        matches=len(rows), home_team_wins=wins, draws=draws, away_team_wins=losses,
        home_team_goals=home_goals, away_team_goals=away_goals,
        average_total_goals=_average(total_goals),
        home_team_home_matches=home_venue, home_team_home_wins=home_venue_wins,
        away_team_home_matches=away_venue, away_team_home_wins=away_venue_wins,
    )
