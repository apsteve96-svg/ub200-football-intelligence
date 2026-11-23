"""End-to-end pre-match analysis pipeline with hard historical coverage gates."""
from __future__ import annotations

from dataclasses import dataclass

from .domain import Match
from .features import HistoricalMatch, TeamRates, team_rates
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

    def __init__(self, *, min_history: int = 5, min_venue_history: int = 3,
                 half_life_days: float = 180.0, shrinkage_matches: float = 5.0,
                 rho: float = -0.06):
        if min_history < 1 or min_venue_history < 1:
            raise ValueError("history thresholds must be positive")
        self.min_history = min_history
        self.min_venue_history = min_venue_history
        self.half_life_days = half_life_days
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
