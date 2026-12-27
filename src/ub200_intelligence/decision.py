"""Decision layer separating the most likely outcome from positive-value bets.

This module does not recommend a wager unless calibrated model probabilities,
a complete same-bookmaker market for de-vigging, fresh odds and sufficient
evidence are supplied. A likely outcome can still be poor value.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Mapping


@dataclass(frozen=True, slots=True)
class Quote:
    market: str
    selection: str
    odds: float
    bookmaker: str
    captured_at: datetime

    def __post_init__(self) -> None:
        if not self.market or not self.selection or not self.bookmaker:
            raise ValueError("market, selection and bookmaker are required")
        if not isfinite(self.odds) or self.odds <= 1.0:
            raise ValueError("decimal odds must be finite and greater than 1")
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class Decision:
    most_likely_result: dict | None
    best_value: dict | None
    confidence: dict
    status: str
    explanations: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def _confidence(
    *, sample_size: int, calibration_matches: int, ece: float | None,
    data_coverage: float, source_quality: float, data_age_minutes: float | None,
) -> tuple[float, list[str]]:
    reasons = []
    if sample_size < 100:
        reasons.append("historique inférieur au minimum de 100 observations")
    if calibration_matches < 200:
        reasons.append("calibration OOS inférieure à 200 matchs")
    if ece is None or not isfinite(ece) or ece > 0.08:
        reasons.append("calibration absente ou ECE supérieur à 0,08")
    if not 0 <= data_coverage <= 1 or not 0 <= source_quality <= 1:
        raise ValueError("coverage and source_quality must be between 0 and 1")
    if data_age_minutes is not None and (not isfinite(data_age_minutes) or data_age_minutes < 0):
        raise ValueError("data_age_minutes must be finite and non-negative")
    sample_factor = min(1.0, sample_size / 500.0)
    calibration_factor = min(1.0, calibration_matches / 500.0)
    ece_factor = max(0.0, 1.0 - (ece / 0.08)) if ece is not None and isfinite(ece) else 0.0
    freshness_factor = 0.5 ** (data_age_minutes / 180.0) if data_age_minutes is not None else 0.0
    if data_age_minutes is None:
        reasons.append("fraîcheur des données du match non fournie")
    score = sample_factor * calibration_factor * ece_factor * data_coverage * source_quality * freshness_factor
    if reasons:
        score = min(score, 0.49)
    return round(score, 3), reasons


def build_decision(
    probabilities: Mapping[str, Mapping[str, float]],
    quotes: list[Quote],
    *,
    as_of: datetime,
    sample_size: int,
    calibration_matches: int,
    ece: float | None,
    data_coverage: float,
    source_quality: float,
    max_odds_age_minutes: int = 180,
    data_age_minutes: float | None = None,
    market_validation: Mapping[str, Mapping[str, float | int]] | None = None,
    min_probability: float = 0.01,
    min_expected_value: float = 0.03,
    min_market_edge: float = 0.02,
) -> Decision:
    """Return separate modal result and value candidate with auditable reasons.

    probabilities maps market -> selection -> calibrated probability.
    Quotes are de-vigged only within identical bookmaker/market snapshots.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if max_odds_age_minutes <= 0 or min_expected_value < 0 or min_market_edge < 0:
        raise ValueError("invalid decision thresholds")
    if not 0 < min_probability < 1:
        raise ValueError("min_probability must be between 0 and 1")
    for market, selections in probabilities.items():
        if not selections or any(not isfinite(p) or not 0 <= p <= 1 for p in selections.values()):
            raise ValueError(f"invalid probabilities for {market}")
        if abs(sum(selections.values()) - 1.0) > 1e-6:
            raise ValueError(f"probabilities for {market} must sum to 1")

    confidence_score, confidence_reasons = _confidence(
        sample_size=sample_size, calibration_matches=calibration_matches,
        ece=ece, data_coverage=data_coverage, source_quality=source_quality,
        data_age_minutes=data_age_minutes,
    )
    explanations = []
    one_x_two = probabilities.get("1X2", {})
    modal = None
    if one_x_two:
        selection, probability = max(one_x_two.items(), key=lambda item: item[1])
        modal = {
            "market": "1X2", "selection": selection, "probability": round(probability, 4),
            "fair_odds": round(1.0 / probability, 3) if probability else None,
            "meaning": "Issue ayant la probabilité statistique la plus élevée; pas nécessairement une bonne valeur.",
        }
        explanations.append(
            f"Résultat le plus probable : {selection} ({probability:.1%}), car c'est l'issue 1X2 ayant la probabilité calibrée la plus élevée."
        )
    else:
        explanations.append("Résultat le plus probable indisponible : probabilités 1X2 absentes.")

    now = as_of.astimezone(timezone.utc)
    groups: dict[tuple[str, str, datetime], list[Quote]] = {}
    for quote in quotes:
        captured = quote.captured_at.astimezone(timezone.utc)
        age = (now - captured).total_seconds() / 60
        if age < 0 or age > max_odds_age_minutes:
            continue
        groups.setdefault((quote.bookmaker, quote.market, captured), []).append(quote)

    candidates = []
    rejected_market_validation = set()
    for (bookmaker, market, captured), group in groups.items():
        validation = (market_validation or {}).get(market)
        if (
            validation is None
            or int(validation.get("sample_size", 0)) < 200
            or not isfinite(float(validation.get("ece", 1.0)))
            or float(validation.get("ece", 1.0)) > 0.08
        ):
            rejected_market_validation.add(market)
            continue
        expected_selections = set(probabilities.get(market, {}))
        quoted_selections = {quote.selection for quote in group}
        if not expected_selections or quoted_selections != expected_selections:
            # Never de-vig an incomplete market snapshot.
            continue
        if len(quoted_selections) != len(group):
            continue
        implied = {q.selection: 1.0 / q.odds for q in group}
        overround = sum(implied.values())
        if overround <= 0:
            continue
        for quote in group:
            model_p = probabilities.get(market, {}).get(quote.selection)
            if model_p is None or model_p <= 0:
                continue
            market_p = implied[quote.selection] / overround
            ev = model_p * quote.odds - 1.0
            edge = model_p - market_p
            if model_p < min_probability or ev < min_expected_value or edge < min_market_edge:
                continue
            candidates.append({
                "market": market, "selection": quote.selection,
                "probability": round(model_p, 4), "offered_odds": quote.odds,
                "fair_odds": round(1.0 / model_p, 3),
                "expected_value": round(ev, 4), "market_edge": round(edge, 4),
                "bookmaker": bookmaker, "odds_captured_at": captured.isoformat(),
                "meaning": "Valeur positive estimée après comparaison avec la cote sans marge du même marché.",
            })
    candidates.sort(key=lambda item: (item["expected_value"], item["market_edge"], item["probability"]), reverse=True)

    best_value = None
    status = "no_value_found"
    if confidence_score >= 0.50 and candidates:
        best_value = candidates[0]
        status = "value_candidate"
        explanations.append(
            f"Meilleure valeur détectée : {best_value['market']} {best_value['selection']} à {best_value['offered_odds']:.2f}. "
            f"Valeur attendue estimée {best_value['expected_value']:+.1%}, avantage sur le marché sans marge {best_value['market_edge']:+.1%}."
        )
    elif candidates:
        status = "abstain_low_confidence"
        explanations.append("Une cote semble présenter un avantage, mais la confiance statistique est insuffisante : aucune sélection de valeur n'est validée.")
    else:
        if rejected_market_validation:
            explanations.append(
                "Valeur refusée : validation hors échantillon propre à ces marchés absente, "
                "inférieure à 200 matchs ou ECE supérieur à 0,08 (" 
                + ", ".join(sorted(rejected_market_validation)) + ")."
            )
        explanations.append("Aucune sélection ne franchit simultanément les seuils de probabilité, de valeur attendue, de validation OOS propre au marché et d'écart au marché avec des cotes fraîches.")

    if confidence_reasons:
        explanations.extend(confidence_reasons)
    explanations.append(
        f"Confiance : {confidence_score:.0%}. Indice fondé sur le volume historique, la calibration OOS, l'ECE, la couverture, la qualité des sources et l'ancienneté des données du match; ce n'est pas une probabilité de gain."
    )
    confidence = {
        "score": confidence_score,
        "label": "élevée" if confidence_score >= 0.75 else "modérée" if confidence_score >= 0.50 else "faible",
        "sample_size": sample_size, "calibration_matches": calibration_matches,
        "ece": ece, "data_coverage": data_coverage,
        "source_quality": source_quality,
        "data_age_minutes": data_age_minutes,
        "odds_max_age_minutes": max_odds_age_minutes,
        "reasons": confidence_reasons,
    }
    return Decision(modal, best_value, confidence, status, tuple(explanations))
