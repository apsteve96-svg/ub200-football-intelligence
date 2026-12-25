"""End-to-end pre-match analysis pipeline with hard historical coverage gates."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .advanced_features import AdvancedMatch, recent_team_profile\nfrom .domain import Match
from .features import HistoricalMatch, team_rates
from .models.expected_goals import ExpectedGoalsModel
from .models.poisson import DixonColesModel, MatchProbabilities


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    match_id: str
    ready: bool
    reasons: tuple[str, ...]
    home_history: int
    away_history: int
    home_venue_history: int
    away_venue_history: int
    expected_goals_home: float | None = None
    expected_goals_away: float | None = None
    probabilities: MatchProbabilities | None = None


class FootballAnalysisEngine:
    """Builds a prediction only when the supplied pre-match history is adequate."""

    def __init__(self, *, min_history: int = 10, min_venue_history: int = 5,
                 half_life_days: float = 180.0, shrinkage_matches: float = 5.0,
                 rho: float = -0.06, external_stats_weight: float = 0.25):
        if min_history < 1 or min_venue_history < 1:
            raise ValueError("history thresholds must be positive")
        self.min_history = min_history
        self.min_venue_history = min_venue_history
        self.half_life_days = half_life_days
        if not 0.0 <= external_stats_weight <= 0.5:
            raise ValueError("external_stats_weight must be between 0 and 0.5")
        self.external_stats_weight = external_stats_weight
        self.shrinkage_matches = shrinkage_matches
        self.expected_goals = ExpectedGoalsModel()
        self.poisson = DixonColesModel(rho=rho)

    def analyze(
        self,
        fixture: Match,
        history: list[HistoricalMatch],
        *,
        league_home_goals: float,
        league_away_goals: float,
        external_team_stats: dict[str, dict[str, float | None]] | None = None,
    ) -> AnalysisResult:
        common = dict(
            before=fixture.kickoff,
            half_life_days=self.half_life_days,
            shrinkage_matches=self.shrinkage_matches,
            prior_for=league_home_goals,
            prior_against=league_away_goals,
        )
        home_all = team_rates(history, team_id=fixture.home_team_id, **common)
        away_common = {**common, "prior_for": league_away_goals, "prior_against": league_home_goals}
        away_all = team_rates(history, team_id=fixture.away_team_id, **away_common)
        home_venue = team_rates(history, team_id=fixture.home_team_id, venue="home", **common)
        away_venue = team_rates(history, team_id=fixture.away_team_id, venue="away", **away_common)

        # API-Football season aggregates are a secondary prior, never a replacement
        # for the leakage-safe match history. Blend only validated venue averages.
        external_team_stats = external_team_stats or {}

        def blend_venue(rate, values, venue: str):
            if not values:
                return rate
            goals_for = values.get(f"{venue}_goals_for")
            goals_against = values.get(f"{venue}_goals_against")
            weight = self.external_stats_weight
            updates = {}
            if isinstance(goals_for, (int, float)) and 0.0 <= goals_for <= 6.0:
                updates["goals_for_per_match"] = (
                    (1.0 - weight) * rate.goals_for_per_match + weight * float(goals_for)
                )
            if isinstance(goals_against, (int, float)) and 0.0 <= goals_against <= 6.0:
                updates["goals_against_per_match"] = (
                    (1.0 - weight) * rate.goals_against_per_match + weight * float(goals_against)
                )
            return replace(rate, **updates) if updates else rate

        home_venue = blend_venue(
            home_venue, external_team_stats.get(fixture.home_team_id), "home"
        )
        away_venue = blend_venue(
            away_venue, external_team_stats.get(fixture.away_team_id), "away"
        )

        reasons = []
        if home_all.matches < self.min_history:
            reasons.append("historique_global_domicile_insuffisant")
        if away_all.matches < self.min_history:
            reasons.append("historique_global_exterieur_insuffisant")
        if home_venue.matches < self.min_venue_history:
            reasons.append("historique_domicile_insuffisant")
        if away_venue.matches < self.min_venue_history:
            reasons.append("historique_exterieur_insuffisant")
        if reasons:
            return AnalysisResult(
                match_id=fixture.match_id,
                ready=False,
                reasons=tuple(reasons),
                home_history=home_all.matches,
                away_history=away_all.matches,
                home_venue_history=home_venue.matches,
                away_venue_history=away_venue.matches,
            )

        rates = self.expected_goals.predict(
            home_at_home=home_venue,
            away_away=away_venue,
            league_home_goals=league_home_goals,
            league_away_goals=league_away_goals,
        )
        # Historical xG is a conservative challenger input, not a substitute
        # for goal history. Require at least five actual xG observations per side.
        advanced_matches = advanced_matches or []
        home_profile = recent_team_profile(
            advanced_matches, team_id=fixture.home_team_id, before=fixture.kickoff, limit=10
        )
        away_profile = recent_team_profile(
            advanced_matches, team_id=fixture.away_team_id, before=fixture.kickoff, limit=10
        )
        xg_weight = 0.15
        if home_profile.xg_coverage >= 5 and home_profile.xg_per_match is not None:
            rates = replace(
                rates,
                home=(1.0 - xg_weight) * rates.home + xg_weight * home_profile.xg_per_match,
            )
        if away_profile.xg_coverage >= 5 and away_profile.xga_per_match is not None:
            rates = replace(
                rates,
                home=(1.0 - xg_weight) * rates.home + xg_weight * away_profile.xga_per_match,
            )
        if away_profile.xg_coverage >= 5 and away_profile.xg_per_match is not None:
            rates = replace(
                rates,
                away=(1.0 - xg_weight) * rates.away + xg_weight * away_profile.xg_per_match,
            )
        if home_profile.xg_coverage >= 5 and home_profile.xga_per_match is not None:
            rates = replace(
                rates,
                away=(1.0 - xg_weight) * rates.away + xg_weight * home_profile.xga_per_match,
            )
        probabilities = self.poisson.predict(rates.home, rates.away)
        return AnalysisResult(
            match_id=fixture.match_id,
            ready=True,
            reasons=(),
            home_history=home_all.matches,
            away_history=away_all.matches,
            home_venue_history=home_venue.matches,
            away_venue_history=away_venue.matches,
            expected_goals_home=rates.home,
            expected_goals_away=rates.away,
            probabilities=probabilities,
        )
