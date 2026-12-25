"""End-to-end pre-match analysis pipeline with hard historical coverage gates."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from math import isfinite

from .advanced_features import AdvancedMatch, recent_team_profile
from .domain import Match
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
    market_ready: dict[str, bool] | None = None
    market_reasons: dict[str, tuple[str, ...]] | None = None


class FootballAnalysisEngine:
    """Builds a prediction only when the supplied pre-match history is adequate."""

    def __init__(self, *, min_history: int = 10, min_venue_history: int = 5,
                 half_life_days: float = 180.0, shrinkage_matches: float = 5.0,
                 rho: float = -0.06, external_stats_weight: float = 0.25,
                 enable_experimental_xg: bool = False,
                 enable_experimental_external_stats: bool = False,
                 max_history_age_days: int = 365,
                 min_market_calibration_matches: int = 200,
                 max_market_ece: float = 0.08):
        if min_history < 1 or min_venue_history < 1:
            raise ValueError("history thresholds must be positive")
        self.min_history = min_history
        self.min_venue_history = min_venue_history
        self.half_life_days = half_life_days
        if not 0.0 <= external_stats_weight <= 0.5:
            raise ValueError("external_stats_weight must be between 0 and 0.5")
        self.external_stats_weight = external_stats_weight
        # Experimental inputs are disabled in production unless a controlled
        # walk-forward evaluation explicitly opts into the candidate path.
        self.enable_experimental_xg = enable_experimental_xg
        self.enable_experimental_external_stats = enable_experimental_external_stats
        if max_history_age_days < 1 or min_market_calibration_matches < 1:
            raise ValueError("abstention thresholds must be positive")
        if not 0.0 < max_market_ece < 1.0:
            raise ValueError("max_market_ece must be between zero and one")
        self.max_history_age_days = max_history_age_days
        self.min_market_calibration_matches = min_market_calibration_matches
        self.max_market_ece = max_market_ece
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
        advanced_matches: list[AdvancedMatch] | None = None,
        calibration_evidence: dict[str, dict[str, float | int]] | None = None,
    ) -> AnalysisResult:
        reasons = []
        if fixture.status.lower() not in {"scheduled", "not_started", "timed"}:
            reasons.append("statut_match_non_pronostiquable")
        if fixture.home_score is not None or fixture.away_score is not None:
            reasons.append("score_deja_renseigne")
        if (
            not isfinite(league_home_goals) or not isfinite(league_away_goals)
            or not 0.2 <= league_home_goals <= 4.0
            or not 0.2 <= league_away_goals <= 4.0
        ):
            reasons.append("moyennes_championnat_absentes_ou_aberrantes")
        seen = set()
        duplicate = False
        for row in history:
            identity = (
                row.kickoff.astimezone().isoformat(),
                row.home_team_id, row.away_team_id,
                row.home_goals, row.away_goals, row.competition_id,
            )
            if identity in seen:
                duplicate = True
                break
            seen.add(identity)
        if duplicate:
            reasons.append("doublon_dans_historique")
        if reasons:
            return AnalysisResult(
                match_id=fixture.match_id, ready=False, reasons=tuple(reasons),
                home_history=0, away_history=0, home_venue_history=0,
                away_venue_history=0,
            )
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

        if self.enable_experimental_external_stats:
            home_venue = blend_venue(
                home_venue, external_team_stats.get(fixture.home_team_id), "home"
            )
            away_venue = blend_venue(
                away_venue, external_team_stats.get(fixture.away_team_id), "away"
            )

        if home_all.matches < self.min_history:
            reasons.append("historique_global_domicile_insuffisant")
        if away_all.matches < self.min_history:
            reasons.append("historique_global_exterieur_insuffisant")
        if home_venue.matches < self.min_venue_history:
            reasons.append("historique_domicile_insuffisant")
        if away_venue.matches < self.min_venue_history:
            reasons.append("historique_exterieur_insuffisant")
        cutoff = fixture.kickoff.astimezone()
        for team_id, label in (
            (fixture.home_team_id, "domicile"),
            (fixture.away_team_id, "exterieur"),
        ):
            team_rows = [
                row for row in history
                if team_id in (row.home_team_id, row.away_team_id)
                and row.kickoff < cutoff
            ]
            if not team_rows or (
                cutoff - max(row.kickoff for row in team_rows)
            ) > timedelta(days=self.max_history_age_days):
                reasons.append(f"historique_trop_ancien_{label}")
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
        # xG is an experimental candidate. Production defaults to the
        # goal-history baseline; only the dedicated walk-forward ablation opts in.
        if self.enable_experimental_xg:
            advanced_matches = advanced_matches or []
            home_profile = recent_team_profile(
                advanced_matches, team_id=fixture.home_team_id,
                before=fixture.kickoff, limit=10,
            )
            away_profile = recent_team_profile(
                advanced_matches, team_id=fixture.away_team_id,
                before=fixture.kickoff, limit=10,
            )
            xg_weight = 0.15
            home_xg_signal = [
                value for value in (home_profile.xg_per_match, away_profile.xga_per_match)
                if value is not None
            ] if home_profile.xg_coverage >= 5 and away_profile.xg_coverage >= 5 else []
            away_xg_signal = [
                value for value in (away_profile.xg_per_match, home_profile.xga_per_match)
                if value is not None
            ] if away_profile.xg_coverage >= 5 and home_profile.xg_coverage >= 5 else []
            if home_xg_signal:
                rates = replace(
                    rates,
                    home=(1.0 - xg_weight) * rates.home
                    + xg_weight * (sum(home_xg_signal) / len(home_xg_signal)),
                )
            if away_xg_signal:
                rates = replace(
                    rates,
                    away=(1.0 - xg_weight) * rates.away
                    + xg_weight * (sum(away_xg_signal) / len(away_xg_signal)),
                )
        try:
            probabilities = self.poisson.predict(rates.home, rates.away)
        except (ValueError, ArithmeticError, OverflowError):
            return AnalysisResult(
                match_id=fixture.match_id, ready=False,
                reasons=("probabilites_invalides_ou_modele_numeriquement_instable",),
                home_history=home_all.matches, away_history=away_all.matches,
                home_venue_history=home_venue.matches,
                away_venue_history=away_venue.matches,
            )

        # Every publishable selection needs its own chronological OOS evidence.
        # Legacy family evidence remains accepted for existing unit tests and callers,
        # but production supplies exact "market|selection" keys.
        evidence = calibration_evidence or {}
        exact_mode = (
            any("|" in str(key) for key in evidence)
            or any(
                isinstance(item, dict)
                and item.get("calibration_scope") == "rolling_competition_pre_match_oos"
                for item in evidence.values()
            )
        )
        market_ready: dict[str, bool] = {}
        market_reasons: dict[str, tuple[str, ...]] = {}

        def validate_evidence(item, *, market_key: str) -> tuple[bool, tuple[str, ...]]:
            failures = []
            if not isinstance(item, dict):
                return False, ("calibration_hors_echantillon_absente",)
            try:
                sample = int(item["sample_size"])
                ece = float(item["ece"])
                raw_ece = float(item["raw_ece"])
                brier = float(item["brier"])
                raw_brier = float(item["raw_brier"])
                log_loss = float(item["log_loss"])
                raw_log_loss = float(item["raw_log_loss"])
                values = (ece, raw_ece, brier, raw_brier, log_loss, raw_log_loss)
                if (
                    not all(isfinite(value) and value >= 0 for value in values)
                    or any(value > 1.0 for value in (ece, raw_ece, brier, raw_brier))
                ):
                    failures.append("metriques_calibration_invalides")
                if item.get("competition_id") != fixture.competition_id:
                    failures.append("championnat_calibration_incompatible")
                kickoff = fixture.kickoff.astimezone(timezone.utc)
                season_start = kickoff.year if kickoff.month >= 8 else kickoff.year - 1
                expected_season = f"{season_start}/{str(season_start + 1)[-2:]}"
                if (
                    item.get("season") != expected_season
                    and item.get("calibration_scope") != "rolling_competition_pre_match_oos"
                ):
                    failures.append("saison_calibration_incompatible")
                validated_at = datetime.fromisoformat(str(item["validated_at"]))
                if validated_at.tzinfo is None or validated_at.utcoffset() is None:
                    failures.append("date_calibration_sans_fuseau")
                else:
                    validation_time = validated_at.astimezone(timezone.utc)
                    if validation_time > kickoff:
                        failures.append("calibration_posterieure_au_match")
                    if (kickoff - validation_time) > timedelta(days=30):
                        failures.append("rapport_calibration_perime")
                if sample < self.min_market_calibration_matches:
                    failures.append("echantillon_calibration_insuffisant")
                if ece > self.max_market_ece:
                    failures.append("ece_superieur_au_seuil")
                if ece > raw_ece + 0.01:
                    failures.append("recalibration_degrade_ece")
                if brier > raw_brier + 0.01:
                    failures.append("recalibration_degrade_brier")
                if log_loss > raw_log_loss + 0.01:
                    failures.append("recalibration_degrade_log_loss")
                if "temperature" in item:
                    temperature = float(item["temperature"])
                    if not isfinite(temperature) or temperature <= 0:
                        failures.append("temperature_calibration_invalide")
            except (KeyError, TypeError, ValueError, OverflowError):
                failures.append("rapport_calibration_incomplet")
            return not failures, tuple(failures)

        if exact_mode:
            from .markets import derive_markets

            candidate_rows = derive_markets(
                self.poisson.score_matrix(rates.home, rates.away),
                one_x_two_probabilities=(
                    probabilities.home_win, probabilities.draw, probabilities.away_win,
                ),
            )
            family_results: dict[str, list[bool]] = {}
            for selection in candidate_rows:
                gate_key = f"{selection.market}|{selection.selection}"
                evidence_key = "1X2" if selection.market == "1X2" else gate_key
                is_ready, failures = validate_evidence(
                    evidence.get(evidence_key), market_key=evidence_key,
                )
                market_ready[gate_key] = is_ready
                market_reasons[gate_key] = failures
                family = "1X2" if selection.market == "double_chance" else selection.market
                family_results.setdefault(family, []).append(is_ready)
            market_ready.update({
                family: bool(values) and all(values)
                for family, values in family_results.items()
            })
            market_reasons.update({
                family: tuple(sorted({
                    reason
                    for selection in candidate_rows
                    if ("1X2" if selection.market == "double_chance" else selection.market) == family
                    for reason in market_reasons.get(
                        f"{selection.market}|{selection.selection}", ()
                    )
                }))
                for family in family_results
            })
        else:
            # Compatibility path for callers still passing family-level evidence.
            market_keys = {
                "1X2": "1X2", "BTTS": "BTTS",
                "total_goals": "total_goals", "asian_handicap": "asian_handicap",
            }
            for market, key in market_keys.items():
                is_ready, failures = validate_evidence(
                    evidence.get(key), market_key=key,
                )
                market_ready[market] = is_ready
                market_reasons[market] = failures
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
            market_ready=market_ready,
            market_reasons=market_reasons,
        )
