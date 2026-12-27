"""Specialist pre-match analyst panel built from leakage-safe team profiles.

Each analyst owns a distinct evidence domain and emits an independent 1X2
probability vector. Missing coverage disables that analyst; it is never
silently imputed. Consensus weights are learned separately from chronological
out-of-sample results by analyst_consensus.fit_analyst_consensus.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Iterable

from .advanced_features import AdvancedMatch, head_to_head_profile, recent_team_profile
from .features import HistoricalMatch, team_rates
from .models.poisson import DixonColesModel


@dataclass(frozen=True, slots=True)
class SpecialistForecast:
    analyst: str
    domain: str
    probabilities: tuple[float, float, float]
    expected_home_goals: float
    expected_away_goals: float
    evidence_matches: int
    evidence_coverage: float
    explanation: str

    def to_dict(self) -> dict:
        return asdict(self)


def _forecast(
    analyst: str, domain: str, home_rate: float, away_rate: float,
    *, evidence_matches: int, evidence_coverage: float, explanation: str,
) -> SpecialistForecast:
    model = DixonColesModel()
    # Keep provider anomalies from producing invalid Poisson rates.
    home_rate = min(8.0, max(0.15, float(home_rate)))
    away_rate = min(8.0, max(0.15, float(away_rate)))
    result = model.predict(home_rate, away_rate)
    return SpecialistForecast(
        analyst=analyst, domain=domain,
        probabilities=(result.home_win, result.draw, result.away_win),
        expected_home_goals=round(home_rate, 4),
        expected_away_goals=round(away_rate, 4),
        evidence_matches=evidence_matches,
        evidence_coverage=round(max(0.0, min(1.0, evidence_coverage)), 3),
        explanation=explanation,
    )


def build_specialist_panel(
    *,
    home_team_id: str,
    away_team_id: str,
    kickoff: datetime,
    history: Iterable[HistoricalMatch],
    advanced_matches: Iterable[AdvancedMatch] = (),
    league_home_goals: float,
    league_away_goals: float,
    minimum_recent_matches: int = 5,
    minimum_xg_coverage: int = 5,
    minimum_h2h_matches: int = 5,
) -> list[SpecialistForecast]:
    """Build independent specialists; every input is strictly pre-kickoff."""
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff must be timezone-aware")
    if home_team_id == away_team_id:
        raise ValueError("home and away teams must differ")
    if minimum_recent_matches < 1 or minimum_xg_coverage < 1 or minimum_h2h_matches < 1:
        raise ValueError("minimum evidence thresholds must be positive")

    history_rows = list(history)
    advanced_rows = list(advanced_matches)
    # The goals-only history is a valid source for form, defence and H2H.
    # Enrich it with advanced rows where available, without double-counting
    # fixtures represented by both stores.
    advanced_keys = {
        (row.kickoff.astimezone(timezone.utc), row.home_team_id, row.away_team_id)
        for row in advanced_rows
    }
    for row in history_rows:
        key = (row.kickoff.astimezone(timezone.utc), row.home_team_id, row.away_team_id)
        if key not in advanced_keys:
            advanced_rows.append(AdvancedMatch(
                kickoff=row.kickoff, home_team_id=row.home_team_id,
                away_team_id=row.away_team_id, home_goals=row.home_goals,
                away_goals=row.away_goals, competition_id=row.competition_id,
            ))
    home_recent = recent_team_profile(
        advanced_rows, team_id=home_team_id, before=kickoff, limit=10,
    )
    away_recent = recent_team_profile(
        advanced_rows, team_id=away_team_id, before=kickoff, limit=10,
    )
    home_venue = team_rates(
        history_rows, team_id=home_team_id, before=kickoff, venue="home",
        prior_for=league_home_goals, prior_against=league_away_goals,
    )
    away_venue = team_rates(
        history_rows, team_id=away_team_id, before=kickoff, venue="away",
        prior_for=league_away_goals, prior_against=league_home_goals,
    )

    panel: list[SpecialistForecast] = []

    # Form analyst: recent results/goals, shrunk toward competition scoring priors.
    if min(home_recent.matches, away_recent.matches) >= minimum_recent_matches:
        h = (home_recent.goals_for_per_match * home_recent.matches
             + league_home_goals * 3) / (home_recent.matches + 3)
        a = (away_recent.goals_for_per_match * away_recent.matches
             + league_away_goals * 3) / (away_recent.matches + 3)
        h_concede = (home_recent.goals_against_per_match * home_recent.matches
                     + league_away_goals * 3) / (home_recent.matches + 3)
        a_concede = (away_recent.goals_against_per_match * away_recent.matches
                     + league_home_goals * 3) / (away_recent.matches + 3)
        panel.append(_forecast(
            "form", "Forme récente et résultats",
            max(0.15, (h + a_concede) / 2),
            max(0.15, (a + h_concede) / 2),
            evidence_matches=min(home_recent.matches, away_recent.matches),
            evidence_coverage=min(1.0, min(home_recent.matches, away_recent.matches) / 10),
            explanation="Projection issue des buts marqués/encaissés sur les dix derniers matchs, avec réduction vers les moyennes du championnat.",
        ))

    # Attack analyst: paired xG data only; never replace missing xG with goals.
    if min(home_recent.xg_coverage, away_recent.xg_coverage) >= minimum_xg_coverage:
        panel.append(_forecast(
            "attack_xg", "Puissance offensive et qualité des occasions",
            max(0.15, (home_recent.xg_per_match + away_recent.xga_per_match) / 2),
            max(0.15, (away_recent.xg_per_match + home_recent.xga_per_match) / 2),
            evidence_matches=min(home_recent.xg_coverage, away_recent.xg_coverage),
            evidence_coverage=min(home_recent.xg_coverage, away_recent.xg_coverage) / 10,
            explanation="Projection fondée sur les xG produits et les xGA concédés; analyste désactivé si la couverture xG est insuffisante.",
        ))

    # Defensive analyst: clean sheets and goals conceded.
    if min(home_recent.matches, away_recent.matches) >= minimum_recent_matches:
        h_def = (home_recent.goals_against_per_match * home_recent.matches
                 + league_away_goals * 3) / (home_recent.matches + 3)
        a_def = (away_recent.goals_against_per_match * away_recent.matches
                 + league_home_goals * 3) / (away_recent.matches + 3)
        panel.append(_forecast(
            "defence", "Solidité défensive",
            max(0.15, (league_home_goals + a_def) / 2),
            max(0.15, (league_away_goals + h_def) / 2),
            evidence_matches=min(home_recent.matches, away_recent.matches),
            evidence_coverage=min(1.0, min(home_recent.matches, away_recent.matches) / 10),
            explanation="Évalue la résistance défensive à partir des buts encaissés récents; les clean sheets restent disponibles dans le profil détaillé.",
        ))

    # Venue analyst: home-only and away-only historical rates.
    if min(home_venue.matches, away_venue.matches) >= 5:
        panel.append(_forecast(
            "venue", "Performance domicile/extérieur",
            max(0.15, (home_venue.goals_for_per_match + away_venue.goals_against_per_match) / 2),
            max(0.15, (away_venue.goals_for_per_match + home_venue.goals_against_per_match) / 2),
            evidence_matches=min(home_venue.matches, away_venue.matches),
            evidence_coverage=min(1.0, min(home_venue.matches, away_venue.matches) / 10),
            explanation="Compare les performances de l'équipe à domicile et de son adversaire à l'extérieur, avec shrinkage statistique.",
        ))

    # H2H analyst: deliberately high minimum because head-to-head samples are small.
    h2h = head_to_head_profile(
        advanced_rows, home_team_id=home_team_id,
        away_team_id=away_team_id, before=kickoff, limit=10,
    )
    if h2h.matches >= minimum_h2h_matches and h2h.average_total_goals is not None:
        home_share = (h2h.home_team_goals + 3 * league_home_goals) / (
            h2h.home_team_goals + h2h.away_team_goals
            + 3 * (league_home_goals + league_away_goals)
        )
        total = (h2h.average_total_goals * h2h.matches
                 + 3 * (league_home_goals + league_away_goals)) / (h2h.matches + 3)
        panel.append(_forecast(
            "head_to_head", "Confrontations directes",
            max(0.15, total * home_share),
            max(0.15, total * (1 - home_share)),
            evidence_matches=h2h.matches,
            evidence_coverage=min(1.0, h2h.matches / 10),
            explanation="Signal secondaire des confrontations directes, fortement ramené aux moyennes du championnat pour limiter le surapprentissage.",
        ))

    return panel
