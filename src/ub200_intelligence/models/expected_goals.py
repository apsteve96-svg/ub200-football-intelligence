"""Expected-goals estimator built from pre-kickoff venue-split team rates."""
from __future__ import annotations

from dataclasses import dataclass

from ..features import TeamRates


@dataclass(frozen=True, slots=True)
class ExpectedGoals:
    home: float
    away: float


class ExpectedGoalsModel:
    """Combines attack and opponent defensive concession relative to league baselines."""

    def __init__(self, *, min_rate: float = 0.15, max_rate: float = 4.5):
        if min_rate <= 0 or max_rate <= min_rate:
            raise ValueError("invalid expected-goals bounds")
        self.min_rate = min_rate
        self.max_rate = max_rate

    @staticmethod
    def _ratio(value: float, baseline: float) -> float:
        if baseline <= 0:
            raise ValueError("league baselines must be positive")
        return value / baseline

    def predict(
        self,
        *,
        home_at_home: TeamRates,
        away_away: TeamRates,
        league_home_goals: float,
        league_away_goals: float,
    ) -> ExpectedGoals:
        if league_home_goals <= 0 or league_away_goals <= 0:
            raise ValueError("league goal baselines must be positive")

        home_attack = self._ratio(home_at_home.goals_for_per_match, league_home_goals)
        away_defence = self._ratio(away_away.goals_against_per_match, league_home_goals)
        away_attack = self._ratio(away_away.goals_for_per_match, league_away_goals)
        home_defence = self._ratio(home_at_home.goals_against_per_match, league_away_goals)

        # Geometric mean limits the influence of one extreme component.
        lambda_home = league_home_goals * (home_attack * away_defence) ** 0.5
        lambda_away = league_away_goals * (away_attack * home_defence) ** 0.5

        return ExpectedGoals(
            home=min(self.max_rate, max(self.min_rate, lambda_home)),
            away=min(self.max_rate, max(self.min_rate, lambda_away)),
        )
