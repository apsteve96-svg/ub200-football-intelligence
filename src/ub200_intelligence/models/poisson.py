"""Independent Poisson and Dixon-Coles scoreline model.

The implementation is intentionally provider-agnostic. Expected-goal rates must
be produced by a separately validated feature model; they are never guessed here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MatchProbabilities:
    expected_home_goals: float
    expected_away_goals: float
    home_win: float
    draw: float
    away_win: float
    btts: float
    over_15: float
    over_25: float
    over_35: float
    most_likely_score: tuple[int, int]
    most_likely_score_probability: float


class DixonColesModel:
    """Independent Poisson model with standard low-score Dixon-Coles correction."""

    def __init__(self, *, max_goals: int = 12, rho: float = -0.06) -> None:
        if not isinstance(max_goals, int) or max_goals < 6:
            raise ValueError("max_goals must be an integer >= 6")
        if not math.isfinite(rho):
            raise ValueError("rho must be finite")
        self.max_goals = max_goals
        self.rho = float(rho)

    @staticmethod
    def _validate_rate(rate: float, name: str) -> float:
        rate = float(rate)
        if not math.isfinite(rate) or rate <= 0.0 or rate > 8.0:
            raise ValueError(f"{name} must be finite and in (0, 8]")
        return rate

    @staticmethod
    def _poisson_pmf(rate: float, max_goals: int) -> list[float]:
        probs = [math.exp(-rate)]
        for goals in range(1, max_goals + 1):
            probs.append(probs[-1] * rate / goals)
        total = sum(probs)
        return [p / total for p in probs]

    def score_matrix(self, lambda_home: float, lambda_away: float) -> list[list[float]]:
        lh = self._validate_rate(lambda_home, "lambda_home")
        la = self._validate_rate(lambda_away, "lambda_away")
        hp = self._poisson_pmf(lh, self.max_goals)
        ap = self._poisson_pmf(la, self.max_goals)
        matrix: list[list[float]] = []
        for h, ph in enumerate(hp):
            row = []
            for a, pa in enumerate(ap):
                tau = 1.0
                if h == 0 and a == 0:
                    tau = 1.0 - lh * la * self.rho
                elif h == 0 and a == 1:
                    tau = 1.0 + lh * self.rho
                elif h == 1 and a == 0:
                    tau = 1.0 + la * self.rho
                elif h == 1 and a == 1:
                    tau = 1.0 - self.rho
                if tau < 0:
                    raise ValueError("rho and expected goals produce a negative score probability")
                row.append(ph * pa * tau)
            matrix.append(row)
        total = sum(sum(row) for row in matrix)
        if not math.isfinite(total) or total <= 0:
            raise ArithmeticError("invalid score probability matrix")
        return [[p / total for p in row] for row in matrix]

    def predict(self, lambda_home: float, lambda_away: float) -> MatchProbabilities:
        matrix = self.score_matrix(lambda_home, lambda_away)
        home = draw = away = btts = over15 = over25 = over35 = 0.0
        best = (-1, -1)
        best_p = -1.0
        for h, row in enumerate(matrix):
            for a, p in enumerate(row):
                if h > a:
                    home += p
                elif h == a:
                    draw += p
                else:
                    away += p
                if h > 0 and a > 0:
                    btts += p
                if h + a > 1.5:
                    over15 += p
                if h + a > 2.5:
                    over25 += p
                if h + a > 3.5:
                    over35 += p
                if p > best_p:
                    best, best_p = (h, a), p
        total = home + draw + away
        if abs(total - 1.0) > 1e-10:
            raise ArithmeticError("1X2 probabilities do not sum to 1")
        return MatchProbabilities(
            expected_home_goals=float(lambda_home),
            expected_away_goals=float(lambda_away),
            home_win=home,
            draw=draw,
            away_win=away,
            btts=btts,
            over_15=over15,
            over_25=over25,
            over_35=over35,
            most_likely_score=best,
            most_likely_score_probability=best_p,
        )
