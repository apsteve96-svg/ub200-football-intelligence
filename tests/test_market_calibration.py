from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.features import HistoricalMatch
from ub200_intelligence.markets import (
    calibrate_market_selections, derive_markets, enforce_market_readiness,
)
from ub200_intelligence.models.poisson import DixonColesModel
from ub200_intelligence.storage import SQLiteStore


KICKOFF = datetime(2026, 11, 23, 20, tzinfo=timezone.utc)


def _fixture():
    return Match("target", "PL", "home", "away", KICKOFF)


def _history():
    rows = []
    for days in range(10, 130, 10):
        rows.append(HistoricalMatch(
            KICKOFF - timedelta(days=days), "home", f"opponent-{days}",
            2, 1, "PL",
        ))
        rows.append(HistoricalMatch(
            KICKOFF - timedelta(days=days + 1), f"visitor-{days}", "away",
            1, 2, "PL",
        ))
    return rows


def _passing_report():
    return {
        "sample_size": 250,
        "ece": 0.03, "raw_ece": 0.05,
        "brier": 0.17, "raw_brier": 0.19,
        "log_loss": 0.50, "raw_log_loss": 0.54,
        "temperature": 1.15,
        "competition_id": "PL",
        "calibration_scope": "rolling_competition_pre_match_oos",
        "validated_at": "2026-11-22T12:00:00+00:00",
    }


def test_engine_requires_calibration_for_each_exact_market_selection():
    engine = FootballAnalysisEngine()
    base = engine.analyze(
        _fixture(), _history(), league_home_goals=1.5, league_away_goals=1.1,
    )
    assert base.expected_goals_home is not None
    matrix = engine.poisson.score_matrix(
        base.expected_goals_home, base.expected_goals_away,
    )
    candidates = derive_markets(matrix)
    evidence = {"1X2": _passing_report()}
    for item in candidates:
        if item.market != "1X2":
            evidence[f"{item.market}|{item.selection}"] = _passing_report()
    evidence["total_goals|Over 2.5"] = {
        **_passing_report(), "sample_size": 80,
    }

    result = engine.analyze(
        _fixture(), _history(), league_home_goals=1.5, league_away_goals=1.1,
        calibration_evidence=evidence,
    )
    assert result.market_ready["1X2|1"] is True
    assert result.market_ready["BTTS|Oui"] is True
    assert result.market_ready["total_goals|Over 2.5"] is False
    assert "echantillon_calibration_insuffisant" in result.market_reasons[
        "total_goals|Over 2.5"
    ]


def test_rolling_evidence_does_not_fall_back_to_family_level_gates():
    result = FootballAnalysisEngine().analyze(
        _fixture(), _history(), league_home_goals=1.5, league_away_goals=1.1,
        calibration_evidence={"1X2": _passing_report()},
    )
    assert result.market_ready["1X2|1"] is True
    assert result.market_ready["double_chance|1X"] is False
    assert result.market_ready["BTTS|Oui"] is False


def test_exact_market_gate_and_temperature_are_applied_before_shortlisting():
    rows = derive_markets(
        DixonColesModel().score_matrix(1.7, 0.9),
    )
    evidence = {
        f"{item.market}|{item.selection}": _passing_report()
        for item in rows if item.market != "1X2"
    }
    calibrated = calibrate_market_selections(rows, evidence)
    original = next(
        item.probability for item in rows
        if item.market == "total_goals" and item.selection == "Over 2.5"
    )
    adjusted = next(
        item.probability for item in calibrated
        if item.market == "total_goals" and item.selection == "Over 2.5"
    )
    assert adjusted != original

    readiness = {
        f"{item.market}|{item.selection}": (
            item.market == "BTTS" and item.selection == "Oui"
        )
        for item in rows
    }
    accepted = enforce_market_readiness(calibrated, readiness)
    assert [(item.market, item.selection) for item in accepted] == [("BTTS", "Oui")]


def test_storage_builds_strict_rolling_oos_evidence_per_selection(tmp_path):
    store = SQLiteStore(tmp_path / "market-calibration.sqlite")
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    matches = []
    predictions = []
    for index in range(350):
        kickoff = start + timedelta(days=index)
        match = Match(
            f"cal-{index}", "PL", f"home-{index % 20}",
            f"away-{(index + 3) % 20}", kickoff,
            status="finished",
            home_score=(index * 7) % 4,
            away_score=(index * 5) % 3,
        )
        matches.append(match)
        predictions.append((
            match,
            {
                "home_win": 0.52, "draw": 0.26, "away_win": 0.22,
                "raw_home_win": 0.58, "raw_draw": 0.24, "raw_away_win": 0.18,
            },
        ))
    # This row is excluded because the forecast was generated after kickoff.
    invalid = Match(
        "late-forecast", "PL", "home-late", "away-late",
        start + timedelta(days=351), status="finished", home_score=1, away_score=0,
    )
    # This future row is excluded even if it already has a stored forecast.
    future = Match(
        "future-row", "PL", "home-future", "away-future",
        start + timedelta(days=400), status="finished", home_score=2, away_score=0,
    )
    recent_unavailable = Match(
        "recent-unavailable", "PL", "home-recent", "away-recent",
        datetime(2026, 12, 25, 23, tzinfo=timezone.utc),
        status="finished", home_score=1, away_score=0,
    )
    store.upsert_matches([*matches, invalid, future, recent_unavailable])
    # Keep fixture recording times before the fixed cutoff; wall-clock time must
    # not make this historical leakage test fail when CI runs on a later date.
    with store.connect() as con:
        con.execute(
            "UPDATE matches SET updated_at=? WHERE competition_id='PL'",
            ("2026-01-01T00:00:00+00:00",),
        )
    batch = [
        (
            match.match_id, "model-v1",
            (match.kickoff - timedelta(hours=2)).isoformat(),
            1.5, 0.9, payload,
        )
        for match, payload in predictions
    ]
    assert store.upsert_model_predictions_batch(batch) == 350
    store.upsert_model_prediction(
        invalid.match_id, "model-v1",
        (invalid.kickoff + timedelta(minutes=1)).isoformat(),
        1.5, 0.9,
        {"home_win": 0.5, "draw": 0.25, "away_win": 0.25},
    )
    store.upsert_model_prediction(
        future.match_id, "model-v1",
        (future.kickoff - timedelta(hours=2)).isoformat(),
        1.5, 0.9,
        {"home_win": 0.5, "draw": 0.25, "away_win": 0.25},
    )
    store.upsert_model_prediction(
        recent_unavailable.match_id, "model-v1",
        (recent_unavailable.kickoff - timedelta(hours=2)).isoformat(),
        1.5, 0.9,
        {"home_win": 0.5, "draw": 0.25, "away_win": 0.25},
    )

    evidence = store.load_market_calibration_evidence(
        "model-v1", competition_id="PL",
        before=datetime(2026, 12, 26, tzinfo=timezone.utc),
        limit=500, calibration_training_minimum=100,
    )
    assert evidence["1X2"]["sample_size"] == 250
    assert evidence["BTTS|Oui"]["sample_size"] == 250
    assert evidence["total_goals|Over 2.5"]["sample_size"] == 250
    assert evidence["asian_handicap|1 -0.5"]["sample_size"] == 250
    assert evidence["combo|1 + Over 1.5"]["sample_size"] == 250
    assert evidence["1X2"]["calibration_scope"] == "rolling_competition_pre_match_oos"
    assert len(store.load_calibration_history(
        "model-v1", competition_id="PL",
        before=datetime(2026, 12, 26, tzinfo=timezone.utc), limit=500,
    )) == 350
