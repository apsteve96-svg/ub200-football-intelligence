"""Transparent specialist analyst panel for pre-match team assessment.

Scores are descriptive 0-100 indices, not probabilities. Missing metrics are
excluded and weights are renormalized; confidence reports sample/data coverage.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Mapping

from .advanced_features import TeamProfile


@dataclass(frozen=True, slots=True)
class AnalystScore:
    analyst: str
    score: float | None
    confidence: float
    observations: int
    components: Mapping[str, float]
    available_weight: float
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TeamAnalystPanel:
    team_id: str
    analysts: Mapping[str, AnalystScore]
    overall_score: float | None
    overall_confidence: float
    overall_available_weight: float

    def to_dict(self) -> dict:
        return {
            "team_id": self.team_id,
            "analysts": {name: asdict(value) for name, value in self.analysts.items()},
            "overall_score": self.overall_score,
            "overall_confidence": self.overall_confidence,
            "overall_available_weight": self.overall_available_weight,
        }


# Specialist weights sum to 100. Correlated attacking indicators are grouped
# inside one specialist to avoid counting every raw statistic as an analyst.
SPECIALIST_WEIGHTS: Mapping[str, float] = {
    "form": 20.0,
    "attack": 25.0,
    "defence": 25.0,
    "chance_creation": 15.0,
    "discipline": 5.0,
    "reliability": 10.0,
}


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def _higher(value: float | None, *, poor: float, strong: float) -> float | None:
    if value is None:
        return None
    if strong <= poor:
        raise ValueError("strong must exceed poor")
    return _clamp((value - poor) / (strong - poor) * 100.0)


def _lower(value: float | None, *, strong: float, poor: float) -> float | None:
    if value is None:
        return None
    if poor <= strong:
        raise ValueError("poor must exceed strong")
    return _clamp((poor - value) / (poor - strong) * 100.0)


def _weighted(
    analyst: str,
    values: Mapping[str, tuple[float | None, float]],
    *,
    observations: int,
    notes: tuple[str, ...] = (),
) -> AnalystScore:
    available = [(name, score, weight) for name, (score, weight) in values.items() if score is not None]
    total_weight = sum(weight for _, _, weight in available)
    if not available or total_weight <= 0:
        return AnalystScore(analyst, None, 0.0, observations, {}, 0.0, notes + ("Données insuffisantes",))
    components = {name: round(float(score), 2) for name, score, _ in available}
    score = sum(float(value) * weight for _, value, weight in available) / total_weight
    coverage = total_weight / sum(weight for _, weight in values.values())
    sample_confidence = min(1.0, observations / 10.0)
    confidence = coverage * sample_confidence
    return AnalystScore(
        analyst=analyst,
        score=round(score, 2),
        confidence=round(confidence, 3),
        observations=observations,
        components=components,
        available_weight=round(coverage, 3),
        notes=notes,
    )


def score_team_analysts(
    profile: TeamProfile,
    *,
    team_id: str,
    minimum_matches: int = 5,
) -> TeamAnalystPanel:
    """Score six specialists from a leakage-safe TeamProfile.

    All inputs must be computed strictly before the target fixture. No missing
    field is interpreted as zero. The caller should retain provider provenance
    separately and must not pass unconfirmed injury/news as confirmed evidence.
    """
    if minimum_matches < 1:
        raise ValueError("minimum_matches must be positive")
    if profile.matches < minimum_matches:
        insufficient = AnalystScore(
            "insufficient_history", None, 0.0, profile.matches, {}, 0.0,
            (f"Historique inférieur au minimum de {minimum_matches} matches",),
        )
        return TeamAnalystPanel(team_id, {"insufficient_history": insufficient}, None, 0.0, 0.0)

    points_per_match = (profile.wins * 3.0 + profile.draws) / profile.matches
    goal_difference = (profile.goals_for - profile.goals_against) / profile.matches
    form = _weighted("form", {
        "points_per_match": (_higher(points_per_match, poor=0.6, strong=2.5), 0.65),
        "goal_difference_per_match": (_higher(goal_difference, poor=-1.5, strong=1.5), 0.35),
    }, observations=profile.matches)

    attack = _weighted("attack", {
        "goals_for_per_match": (_higher(profile.goals_for_per_match, poor=0.3, strong=2.5), 0.40),
        "xg_per_match": (_higher(profile.xg_per_match, poor=0.3, strong=2.5), 0.35),
        "shots_on_target_per_match": (_higher(profile.shots_on_target_per_match, poor=1.0, strong=8.0), 0.25),
    }, observations=profile.matches)

    defence = _weighted("defence", {
        "goals_against_per_match": (_lower(profile.goals_against_per_match, strong=0.3, poor=2.5), 0.45),
        "xga_per_match": (_lower(profile.xga_per_match, strong=0.3, poor=2.5), 0.35),
        "clean_sheet_rate": (_higher(profile.clean_sheets / profile.matches, poor=0.0, strong=0.65), 0.20),
    }, observations=profile.matches)

    chance_creation = _weighted("chance_creation", {
        "shots_per_match": (_higher(profile.shots_per_match, poor=4.0, strong=22.0), 0.35),
        "big_chances_per_match": (_higher(profile.big_chances_per_match, poor=0.0, strong=3.0), 0.40),
        "corners_for_per_match": (_higher(profile.corners_for_per_match, poor=1.0, strong=9.0), 0.25),
    }, observations=profile.matches)

    discipline = _weighted("discipline", {
        "fouls_per_match": (_lower(profile.fouls_per_match, strong=7.0, poor=22.0), 0.30),
        "yellow_cards_per_match": (_lower(profile.yellow_cards_per_match, strong=0.5, poor=4.0), 0.45),
        "red_cards_per_match": (_lower(profile.red_cards_per_match, strong=0.0, poor=0.5), 0.25),
    }, observations=profile.matches)

    # Reliability rewards broad, paired coverage. It does not infer that
    # missing data means poor performance.
    coverage_rates = [
        profile.xg_coverage / profile.matches,
        profile.shots_coverage / profile.matches,
        profile.shots_on_target_coverage / profile.matches,
        profile.big_chances_coverage / profile.matches,
        profile.corners_coverage / profile.matches,
        profile.fouls_coverage / profile.matches,
        profile.yellow_cards_coverage / profile.matches,
        profile.red_cards_coverage / profile.matches,
    ]
    reliability = _weighted("reliability", {
        "advanced_data_coverage": (sum(coverage_rates) / len(coverage_rates) * 100.0, 1.0),
    }, observations=profile.matches)

    analysts = {
        item.analyst: item
        for item in (form, attack, defence, chance_creation, discipline, reliability)
    }
    available = [
        (name, item.score, SPECIALIST_WEIGHTS[name])
        for name, item in analysts.items()
        if item.score is not None
    ]
    total_weight = sum(weight for _, _, weight in available)
    if total_weight == 0:
        overall = None
        confidence = available_weight = 0.0
    else:
        overall = round(sum(float(score) * weight for _, score, weight in available) / total_weight, 2)
        available_weight = total_weight / sum(SPECIALIST_WEIGHTS.values())
        confidence = sum(
            analysts[name].confidence * weight for name, _, weight in available
        ) / total_weight * available_weight
    return TeamAnalystPanel(
        team_id=team_id,
        analysts=analysts,
        overall_score=overall,
        overall_confidence=round(confidence, 3),
        overall_available_weight=round(available_weight, 3),
    )


def compare_teams(
    home: TeamAnalystPanel, away: TeamAnalystPanel
) -> dict[str, float | str | None]:
    """Return score differentials from the home team's perspective."""
    common = set(home.analysts) & set(away.analysts)
    differences: dict[str, float | str | None] = {}
    for name in sorted(common):
        left, right = home.analysts[name], away.analysts[name]
        differences[name] = (
            round(left.score - right.score, 2)
            if left.score is not None and right.score is not None else None
        )
    differences["overall"] = (
        round(home.overall_score - away.overall_score, 2)
        if home.overall_score is not None and away.overall_score is not None else None
    )
    differences["interpretation"] = "positif = avantage domicile; négatif = avantage extérieur"
    return differences
