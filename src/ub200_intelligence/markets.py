"""Probability derivation and value screening for common football markets.

Probabilities are derived only from a validated score matrix. This module does not
invent odds, team news, corners, cards or player props.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Iterable


@dataclass(frozen=True, slots=True)
class MarketSelection:
    market: str
    selection: str
    probability: float
    fair_odds: float
    offered_odds: float | None = None
    expected_value: float | None = None


def _sum(matrix: list[list[float]], predicate) -> float:
    return sum(p for h, row in enumerate(matrix) for a, p in enumerate(row) if predicate(h, a))


def derive_markets(
    matrix: list[list[float]],
    *,
    one_x_two_probabilities: tuple[float, float, float] | None = None,
) -> list[MarketSelection]:
    """Derive 1X2, double chance, totals, BTTS, team totals and combinations."""
    if not matrix or any(not row for row in matrix):
        raise ValueError("score matrix must be non-empty")
    width = len(matrix[0])
    if any(len(row) != width for row in matrix):
        raise ValueError("score matrix must be rectangular")
    if any(p < 0 for row in matrix for p in row):
        raise ValueError("score probabilities cannot be negative")
    total = sum(map(sum, matrix))
    if abs(total - 1.0) > 1e-8:
        raise ValueError("score matrix must sum to 1")

    markets: list[tuple[str, str, float]] = []
    add = markets.append
    home = _sum(matrix, lambda h, a: h > a)
    draw = _sum(matrix, lambda h, a: h == a)
    away = _sum(matrix, lambda h, a: h < a)
    if one_x_two_probabilities is not None:
        calibrated = tuple(float(value) for value in one_x_two_probabilities)
        if (
            len(calibrated) != 3
            or any(not isfinite(value) or not 0.0 <= value <= 1.0 for value in calibrated)
            or abs(sum(calibrated) - 1.0) > 1e-8
        ):
            raise ValueError("calibrated 1X2 probabilities must be a valid probability triple")
        home, draw, away = calibrated
    btts_yes = _sum(matrix, lambda h, a: h > 0 and a > 0)
    over = {line: _sum(matrix, lambda h, a, n=line: h + a > n) for line in (0, 1, 2, 3, 4)}
    home_over = {line: _sum(matrix, lambda h, a, n=line: h > n) for line in (0, 1, 2)}
    away_over = {line: _sum(matrix, lambda h, a, n=line: a > n) for line in (0, 1, 2)}

    add(("1X2", "1", home))
    add(("1X2", "N", draw))
    add(("1X2", "2", away))
    add(("double_chance", "1X", home + draw))
    add(("double_chance", "X2", draw + away))
    add(("double_chance", "12", home + away))
    add(("BTTS", "Oui", btts_yes))
    add(("BTTS", "Non", 1.0 - btts_yes))
    for line, threshold in zip((0.5, 1.5, 2.5, 3.5, 4.5), range(5)):
        add(("total_goals", f"Over {line}", over[threshold]))
        add(("total_goals", f"Under {line}", 1.0 - over[threshold]))
    for side, values in (("home", home_over), ("away", away_over)):
        for line, threshold in zip((0.5, 1.5, 2.5), range(3)):
            add((f"{side}_team_goals", f"Over {line}", values[threshold]))
            add((f"{side}_team_goals", f"Under {line}", 1.0 - values[threshold]))

    # Half-goal Asian handicaps have no push outcome; integer and quarter
    # lines are omitted because they require non-binary settlement handling.
    for handicap in (-2.5, -1.5, -0.5, 0.5, 1.5, 2.5):
        add(("asian_handicap", f"1 {handicap:+g}", _sum(
            matrix, lambda h, a, n=handicap: h + n > a
        )))
        add(("asian_handicap", f"2 {-handicap:+g}", _sum(
            matrix, lambda h, a, n=handicap: a - n > h
        )))
    add(("combo", "BTTS Oui + Over 2.5", _sum(matrix, lambda h, a: h > 0 and a > 0 and h + a >= 3)))
    add(("combo", "BTTS Non + Under 2.5", _sum(matrix, lambda h, a: (h == 0 or a == 0) and h + a <= 2)))
    add(("combo", "1 + Over 1.5", _sum(matrix, lambda h, a: h > a and h + a >= 2)))
    add(("combo", "2 + Over 1.5", _sum(matrix, lambda h, a: h < a and h + a >= 2)))

    return [
        MarketSelection(market, selection, min(1.0, max(0.0, probability)),
                        (1.0 / probability if probability > 0 else float("inf")))
        for market, selection, probability in markets
    ]


def screen_value(
    selections: Iterable[MarketSelection],
    odds: dict[tuple[str, str], float],
    *,
    min_probability: float = 0.55,
    min_expected_value: float = 0.03,
    max_selections: int = 5,
) -> list[MarketSelection]:
    """Keep only priced selections meeting probability and expected-value gates."""
    if not 0 < min_probability < 1 or min_expected_value < 0 or max_selections < 1:
        raise ValueError("invalid selection thresholds")
    candidates = []
    for item in selections:
        offered = odds.get((item.market, item.selection))
        if offered is None or offered <= 1.0:
            continue
        ev = item.probability * offered - 1.0
        if item.probability >= min_probability and ev >= min_expected_value:
            candidates.append(MarketSelection(
                item.market, item.selection, item.probability, item.fair_odds,
                offered_odds=offered, expected_value=ev,
            ))
    candidates.sort(key=lambda x: (x.expected_value or 0.0, x.probability), reverse=True)
    # Avoid flooding a card with near-identical selections from one market family.
    chosen = []
    seen_families = set()
    for item in candidates:
        if item.market in seen_families:
            continue
        chosen.append(item)
        seen_families.add(item.market)
        if len(chosen) >= max_selections:
            break
    return chosen


def model_shortlist(
    selections: Iterable[MarketSelection],
    *,
    min_probability: float = 0.60,
    max_probability: float = 0.85,
) -> list[MarketSelection]:
    """Choose one model-only candidate from a fixture; never imply bookmaker value."""
    if not 0 < min_probability < max_probability < 1:
        raise ValueError("invalid shortlist probability range")
    eligible = [
        item for item in selections
        if item.market in {
            "1X2", "double_chance", "BTTS", "total_goals",
            "home_team_goals", "away_team_goals", "asian_handicap", "combo",
        }
        and min_probability <= item.probability <= max_probability
    ]
    eligible.sort(key=lambda item: item.probability, reverse=True)
    return eligible[:1]


def calibrate_market_selections(
    selections: Iterable[MarketSelection],
    calibration_evidence: dict[str, dict[str, object]] | None,
) -> list[MarketSelection]:
    """Apply each selection's pre-match OOS binary temperature, if validated."""
    from .calibration import binary_temperature_scale

    evidence = calibration_evidence or {}
    calibrated = []
    for item in selections:
        if item.market == "1X2":
            calibrated.append(item)
            continue
        report = evidence.get(f"{item.market}|{item.selection}")
        if not isinstance(report, dict) or "temperature" not in report:
            calibrated.append(item)
            continue
        try:
            temperature = float(report["temperature"])
            probability = binary_temperature_scale(item.probability, temperature)
        except (TypeError, ValueError, OverflowError):
            calibrated.append(item)
            continue
        calibrated.append(MarketSelection(
            item.market, item.selection, probability,
            (1.0 / probability if probability > 0 else float("inf")),
            item.offered_odds, item.expected_value,
        ))
    return calibrated


def enforce_market_readiness(
    selections: Iterable[MarketSelection],
    market_ready: dict[str, bool] | None,
) -> list[MarketSelection]:
    """Drop every selection whose market family has not passed its abstention gate."""
    readiness = market_ready or {}
    family_gate = {
        "1X2": "1X2",
        "double_chance": "1X2",
        "BTTS": "BTTS",
        "total_goals": "total_goals",
        "home_team_goals": "home_team_goals",
        "away_team_goals": "away_team_goals",
        "asian_handicap": "asian_handicap",
        "combo": "combo",
    }
    accepted = []
    for item in selections:
        exact_key = f"{item.market}|{item.selection}"
        family_key = family_gate.get(item.market)
        if exact_key in readiness:
            allowed = readiness.get(exact_key) is True
        else:
            allowed = family_key is not None and readiness.get(family_key) is True
        if allowed:
            accepted.append(item)
    return accepted
