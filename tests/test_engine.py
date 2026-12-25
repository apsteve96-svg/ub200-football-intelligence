from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.features import HistoricalMatch


KICKOFF = datetime(2026, 11, 23, 20, tzinfo=timezone.utc)


def fixture():
    return Match("fd:next", "PL", "A", "B", KICKOFF)


def history():
    rows = []
    for days in range(10, 130, 10):
        rows.append(HistoricalMatch(KICKOFF - timedelta(days=days), "A", f"C{days}", 2, 1, "PL"))
        rows.append(HistoricalMatch(KICKOFF - timedelta(days=days + 1), f"D{days}", "B", 1, 2, "PL"))
    return rows


def test_engine_produces_probabilities_when_history_is_sufficient():
    result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is True
    assert result.probabilities is not None
    assert result.expected_goals_home > 0
    assert result.expected_goals_away > 0


def test_engine_abstains_when_history_is_insufficient():
    result = FootballAnalysisEngine().analyze(
        fixture(), history()[:2], league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is False
    assert result.probabilities is None
    assert result.reasons



def test_external_venue_statistics_are_experimental_and_disabled_by_default():
    engine = FootballAnalysisEngine()
    baseline = engine.analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    stats = {
        "A": {"home_goals_for": 2.8, "home_goals_against": 0.4},
        "B": {"away_goals_for": 0.4, "away_goals_against": 2.5},
    }
    default_result = engine.analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        external_team_stats=stats,
    )
    experimental = FootballAnalysisEngine(
        enable_experimental_external_stats=True
    ).analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        external_team_stats=stats,
    )
    assert default_result.expected_goals_home == baseline.expected_goals_home
    assert default_result.expected_goals_away == baseline.expected_goals_away
    assert experimental.expected_goals_home != baseline.expected_goals_home
    assert experimental.expected_goals_away != baseline.expected_goals_away


def test_advanced_xg_is_experimental_and_disabled_by_default():
    from datetime import datetime, timedelta, timezone
    from ub200_intelligence.advanced_features import AdvancedMatch

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    advanced = [
        AdvancedMatch(
            kickoff=base + timedelta(days=i),
            home_team_id="A" if i % 2 == 0 else "C",
            away_team_id="B" if i % 2 == 0 else "A",
            home_goals=2, away_goals=0, competition_id="test",
            home_xg=2.8 if i % 2 == 0 else 2.6,
            away_xg=0.4 if i % 2 == 0 else 0.5,
        )
        for i in range(10)
    ]
    baseline = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    default_result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        advanced_matches=advanced,
    )
    candidate = FootballAnalysisEngine(enable_experimental_xg=True).analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        advanced_matches=advanced,
    )
    assert default_result.ready is True
    assert default_result.expected_goals_home == baseline.expected_goals_home
    assert candidate.expected_goals_home != baseline.expected_goals_home


def _passing_calibration_evidence():
    return {
        market: {
            "sample_size": 250, "ece": 0.04, "raw_ece": 0.06,
            "brier": 0.18, "raw_brier": 0.19,
            "log_loss": 0.52, "raw_log_loss": 0.54,
            "competition_id": "PL", "season": "2026/27",
            "validated_at": "2026-11-22T12:00:00+00:00",
        }
        for market in ("1X2", "BTTS", "total_goals", "asian_handicap")
    }


def test_engine_refuses_finished_or_invalid_fixtures():
    from dataclasses import replace

    engine = FootballAnalysisEngine()
    for changed in (
        replace(fixture(), status="finished"),
        replace(fixture(), home_score=1, away_score=0),
    ):
        result = engine.analyze(
            changed, history(), league_home_goals=1.5, league_away_goals=1.1
        )
        assert result.ready is False
        assert result.probabilities is None
        assert result.reasons


def test_engine_refuses_aberrant_competition_priors_and_duplicate_history():
    engine = FootballAnalysisEngine()
    invalid_prior = engine.analyze(
        fixture(), history(), league_home_goals=0.0, league_away_goals=1.1
    )
    assert invalid_prior.ready is False
    assert "moyennes_championnat_absentes_ou_aberrantes" in invalid_prior.reasons

    duplicated = history() + [history()[0]]
    duplicate_result = engine.analyze(
        fixture(), duplicated, league_home_goals=1.5, league_away_goals=1.1
    )
    assert duplicate_result.ready is False
    assert "doublon_dans_historique" in duplicate_result.reasons


def test_market_picks_are_refused_without_independent_calibration_evidence():
    result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is True
    assert result.probabilities is not None
    assert result.market_ready == {
        "1X2": False, "BTTS": False,
        "total_goals": False, "asian_handicap": False,
    }
    assert all(
        "calibration_hors_echantillon_absente" in reasons
        for reasons in result.market_reasons.values()
    )


def test_market_calibration_gates_are_independent_and_strict():
    evidence = _passing_calibration_evidence()
    evidence["BTTS"] = {
        **evidence["BTTS"], "sample_size": 80,
    }
    evidence["asian_handicap"] = {
        **evidence["asian_handicap"], "ece": 0.15,
    }
    result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        calibration_evidence=evidence,
    )
    assert result.market_ready == {
        "1X2": True, "BTTS": False,
        "total_goals": True, "asian_handicap": False,
    }
    assert "echantillon_calibration_insuffisant" in result.market_reasons["BTTS"]
    assert "ece_superieur_au_seuil" in result.market_reasons["asian_handicap"]


def test_engine_refuses_stale_history():
    from datetime import timedelta

    old = [
        HistoricalMatch(
            KICKOFF - timedelta(days=500 + days), row.home_team_id,
            row.away_team_id, row.home_goals, row.away_goals, row.competition_id,
        )
        for days, row in enumerate(history())
    ]
    result = FootballAnalysisEngine().analyze(
        fixture(), old, league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is False
    assert any(reason.startswith("historique_trop_ancien") for reason in result.reasons)


def test_market_calibration_must_match_competition_season_and_be_pre_match():
    evidence = _passing_calibration_evidence()
    evidence["BTTS"] = {
        **evidence["BTTS"], "competition_id": "PD",
    }
    evidence["total_goals"] = {
        **evidence["total_goals"], "validated_at": "2026-11-24T12:00:00+00:00",
    }
    evidence["asian_handicap"] = {
        **evidence["asian_handicap"], "season": "2025/26",
    }
    result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        calibration_evidence=evidence,
    )
    assert result.market_ready["1X2"] is True
    assert result.market_ready["BTTS"] is False
    assert "championnat_calibration_incompatible" in result.market_reasons["BTTS"]
    assert result.market_ready["total_goals"] is False
    assert "calibration_posterieure_au_match" in result.market_reasons["total_goals"]
    assert result.market_ready["asian_handicap"] is False
    assert "saison_calibration_incompatible" in result.market_reasons["asian_handicap"]
