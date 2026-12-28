from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from ub200_intelligence.api import main as api
from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore


def test_health_is_public():
    response = TestClient(api.app).get("/health")
    assert response.status_code == 200
    assert response.json()["version"] == "1.0.0"


def test_production_refuses_missing_token(monkeypatch):
    monkeypatch.setenv("UB200_ENV", "production")
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    response = TestClient(api.app).get("/api/v1/summary")
    assert response.status_code == 503


def test_summary_and_match_list_read_persisted_database(tmp_path, monkeypatch):
    database = tmp_path / "ub200.db"
    store = SQLiteStore(database)
    fixture = Match(
        match_id="fd:test-fixture:1",
        competition_id="PL",
        home_team_id="fd:home",
        away_team_id="fd:away",
        kickoff=datetime.now(timezone.utc) + timedelta(days=1),
        home_team_name="Home FC",
        away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    monkeypatch.setattr(api, "_path", lambda: database)
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")

    client = TestClient(api.app)
    summary = client.get("/api/v1/summary")
    matches = client.get("/api/v1/matches?competition=PL&upcoming_only=true")

    assert summary.status_code == 200
    assert summary.json()["matches"] == 1
    assert summary.json()["upcoming"] == 1
    assert matches.status_code == 200
    assert matches.json()["items"][0]["home_team"] == "Home FC"
    assert matches.json()["items"][0]["away_team"] == "Away FC"
    assert matches.json()["upcoming_only"] is True
    with api._store().connect() as connection:
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1


def test_decision_endpoint_is_analysis_only_and_refuses_value_without_odds():
    client = TestClient(api.app)
    response = client.post("/api/v1/decision/analyze", json={
        "probabilities": {"1X2": {"1": 0.55, "N": 0.25, "2": 0.20}},
        "quotes": [],
        "sample_size": 500,
        "calibration_matches": 500,
        "ece": 0.02,
        "data_coverage": 1.0,
        "source_quality": 1.0,
        "data_age_minutes": 10.0,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["most_likely_result"]["selection"] == "1"
    assert payload["best_value"] is None
    assert payload["execution"]["enabled"] is False
    assert payload["execution"]["storage_mutation"] is False


def test_decision_endpoint_rejects_missing_data_freshness():
    client = TestClient(api.app)
    response = client.post("/api/v1/decision/analyze", json={
        "probabilities": {"1X2": {"1": 0.55, "N": 0.25, "2": 0.20}},
        "quotes": [],
        "sample_size": 500,
        "calibration_matches": 500,
        "ece": 0.02,
        "data_coverage": 1.0,
        "source_quality": 1.0,
    })
    assert response.status_code == 200
    assert response.json()["confidence"]["score"] == 0.0
    assert "fraîcheur des données du match non fournie" in response.json()["confidence"]["reasons"]


def test_analyst_consensus_api_fits_weights_without_activating_them():
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    forecasts = []
    for index in range(210):
        kickoff = start + timedelta(days=index)
        outcome = "H" if index % 2 == 0 else "A"
        home = [0.70, 0.15, 0.15] if outcome == "H" else [0.20, 0.15, 0.65]
        away = [0.60, 0.20, 0.20] if outcome == "H" else [0.25, 0.20, 0.55]
        for analyst, probabilities in (("availability", home), ("form", away)):
            forecasts.append({
                "fixture_id": f"fixture-{index}",
                "kickoff": kickoff.isoformat(),
                "issued_at": (kickoff - timedelta(hours=2)).isoformat(),
                "analyst": analyst,
                "probabilities": probabilities,
                "outcome": outcome,
            })
    response = TestClient(api.app).post(
        "/api/v1/analysts/consensus/evaluate",
        json={"forecasts": forecasts, "minimum_fixtures": 200, "minimum_validation_fixtures": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "validated_candidate"
    assert abs(sum(payload["weights"].values()) - 1.0) < 1e-5
    assert payload["validation_fixtures"] >= 50
    assert payload["activation_allowed"] is False
    assert payload["execution_enabled"] is False


def test_analyst_consensus_api_rejects_forecasts_issued_after_kickoff():
    kickoff = datetime(2026, 12, 27, 15, tzinfo=timezone.utc)
    response = TestClient(api.app).post(
        "/api/v1/analysts/consensus/evaluate",
        json={"forecasts": [{
            "fixture_id": "late",
            "kickoff": kickoff.isoformat(),
            "issued_at": (kickoff + timedelta(minutes=1)).isoformat(),
            "analyst": "form",
            "probabilities": [0.5, 0.25, 0.25],
            "outcome": "H",
        }]},
    )
    assert response.status_code == 422



def test_stored_match_decision_reads_predictions_calibration_and_bookmaker_quotes(tmp_path, monkeypatch):
    from datetime import timedelta
    database = tmp_path / "decision.db"
    store = SQLiteStore(database)
    kickoff = datetime.now(timezone.utc) + timedelta(days=2)
    fixture = Match(
        match_id="test:decision:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=kickoff, home_team_name="Home FC", away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    generated = (kickoff - timedelta(hours=3)).isoformat()
    store.upsert_model_prediction(
        fixture.match_id, "test-model", generated, 1.6, 0.9,
        {"home_win": 0.55, "draw": 0.25, "away_win": 0.20},
    )
    with store.connect() as con:
        con.execute(
            """INSERT INTO market_probabilities
            (match_id,model_version,generated_at,market,selection,probability)
            VALUES (?,?,?,?,?,?)""",
            (fixture.match_id, "test-model", generated, "1X2", "1", 0.55),
        )
        con.execute(
            """INSERT INTO market_probabilities
            (match_id,model_version,generated_at,market,selection,probability)
            VALUES (?,?,?,?,?,?)""",
            (fixture.match_id, "test-model", generated, "1X2", "N", 0.25),
        )
        con.execute(
            """INSERT INTO market_probabilities
            (match_id,model_version,generated_at,market,selection,probability)
            VALUES (?,?,?,?,?,?)""",
            (fixture.match_id, "test-model", generated, "1X2", "2", 0.20),
        )
        con.execute(
            """INSERT INTO market_quote_snapshots
            (match_id,captured_at,bookmaker,market,selection,line,odds,provider)
            VALUES (?,?,?,?,?,?,?,?)""",
            (fixture.match_id, datetime.now(timezone.utc).isoformat(), "book-a",
             "1X2", "1", 0.0, 2.0, "test"),
        )
        con.execute(
            """INSERT INTO market_quote_snapshots
            (match_id,captured_at,bookmaker,market,selection,line,odds,provider)
            VALUES (?,?,?,?,?,?,?,?)""",
            (fixture.match_id, datetime.now(timezone.utc).isoformat(), "book-a",
             "1X2", "N", 0.0, 4.0, "test"),
        )
        con.execute(
            """INSERT INTO market_quote_snapshots
            (match_id,captured_at,bookmaker,market,selection,line,odds,provider)
            VALUES (?,?,?,?,?,?,?,?)""",
            (fixture.match_id, datetime.now(timezone.utc).isoformat(), "book-a",
             "1X2", "2", 0.0, 5.0, "test"),
        )
    monkeypatch.setattr(api, "_path", lambda: database)
    monkeypatch.setenv("UB200_MODEL_VERSION", "test-model")
    response = TestClient(api.app).get(
        f"/api/v1/matches/{fixture.match_id}/decision?model_version=test-model"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["fixture"]["match_id"] == fixture.match_id
    assert body["quote_count"] == 3
    assert body["best_value"] is None  # No genuine OOS calibration archive in this fixture.
    assert body["execution"]["enabled"] is False
    assert body["execution"]["storage_mutation"] is False
    with api._store().connect() as con:
        assert con.execute("PRAGMA query_only").fetchone()[0] == 1


def test_stored_match_decision_refuses_missing_prematch_prediction(tmp_path, monkeypatch):
    database = tmp_path / "empty-decision.db"
    store = SQLiteStore(database)
    kickoff = datetime.now(timezone.utc) + timedelta(days=1)
    fixture = Match(
        match_id="test:no-prediction", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=kickoff, home_team_name="Home FC", away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    monkeypatch.setattr(api, "_path", lambda: database)
    response = TestClient(api.app).get(
        f"/api/v1/matches/{fixture.match_id}/decision?model_version=missing"
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "prematch_prediction_not_found"


def test_stored_decision_endpoint_uses_api_token_guard(monkeypatch):
    monkeypatch.setenv("UB200_ENV", "production")
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    response = TestClient(api.app).get(
        "/api/v1/matches/fd%3Aprivate-fixture/decision"
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "api_token_not_configured"



def test_stored_specialist_api_reads_forecasts_and_monitoring_consensus(tmp_path, monkeypatch):
    import json

    database = tmp_path / "specialists-api.db"
    store = SQLiteStore(database)
    kickoff = datetime.now(timezone.utc) + timedelta(days=1)
    fixture = Match(
        match_id="test:specialists:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=kickoff, home_team_name="Home FC", away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    issued = (kickoff - timedelta(hours=2)).isoformat()
    with store.connect() as con:
        for analyst, probs in (
            ("form", (0.60, 0.22, 0.18)),
            ("defence", (0.50, 0.28, 0.22)),
        ):
            con.execute(
                """INSERT INTO specialist_forecasts
                   (match_id,model_version,analyst,issued_at,kickoff,
                    home_probability,draw_probability,away_probability,
                    expected_home_goals,expected_away_goals,evidence_matches,
                    evidence_coverage,explanation)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    fixture.match_id, "specialist-panel-v1", analyst, issued,
                    kickoff.isoformat(), *probs, 1.6, 0.8, 10, 1.0,
                    f"{analyst} explanation",
                ),
            )
        con.execute(
            """INSERT INTO specialist_consensus_runs
               (run_id,model_version,generated_at,status,training_fixtures,
                validation_fixtures,weights_json,metrics_json,confidence,activation_status)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                "run-1", "specialist-panel-v1", datetime.now(timezone.utc).isoformat(),
                "validated_candidate", 500, 200,
                json.dumps({"form": 0.6, "defence": 0.4}),
                json.dumps({"consensus_brier": 0.4}), 0.8,
                "monitor_only_requires_incumbent_model_comparison",
            ),
        )
    monkeypatch.setattr(api, "_path", lambda: database)
    response = TestClient(api.app).get(
        f"/api/v1/matches/{fixture.match_id}/analysts"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["analysts"]) == 2
    assert payload["specialist_consensus"]["production_override"] is False
    assert payload["specialist_consensus"]["probabilities"]["home"] == 0.56
    assert payload["latest_validation"]["activation_status"].startswith("monitor_only")


def test_history_performance_endpoint_reports_settled_and_priced_results(tmp_path, monkeypatch):
    database = tmp_path / "history.db"
    store = SQLiteStore(database)
    fixture = Match(
        match_id="history:fixture:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=datetime.now(timezone.utc) - timedelta(days=1),
        status="finished", home_score=2, away_score=1,
        home_team_name="Home FC", away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    with store.connect() as con:
        con.executemany(
            """INSERT INTO selection_settlements
               (selection_date,match_id,model_version,market,selection,outcome,
                home_score,away_score,settled_at,offered_odds,profit_units)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [
                ("2026-12-26","history:fixture:1","model-v1","1X2","1","won",2,1,
                 "2026-12-26T20:00:00+00:00",2.0,1.0),
                ("2026-12-26","history:fixture:1","model-v1","BTTS","Oui","lost",2,1,
                 "2026-12-26T20:00:00+00:00",None,None),
            ],
        )
    monkeypatch.setattr(api, "_path", lambda: database)
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")

    response = TestClient(api.app).get("/api/v1/history/performance?competition=PL")
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["settled"] == 2
    assert payload["summary"]["wins"] == 1
    assert payload["summary"]["losses"] == 1
    assert payload["summary"]["priced"] == 1
    assert payload["summary"]["roi_percent"] == 100.0
    assert len(payload["items"]) == 2


def test_match_list_defaults_to_upcoming_only_and_free_competitions(tmp_path, monkeypatch):
    database = tmp_path / "upcoming-default.db"
    store = SQLiteStore(database)
    now = datetime.now(timezone.utc)
    allowed = Match(
        match_id="fd:upcoming:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=now + timedelta(days=1),
        home_team_name="Home FC", away_team_name="Away FC",
    )
    old = Match(
        match_id="fd:finished:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=now - timedelta(days=1), status="finished",
        home_score=1, away_score=0,
        home_team_name="Home FC", away_team_name="Away FC",
    )
    other_provider = Match(
        match_id="sportmonks:upcoming:1", competition_id="PL",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=now + timedelta(days=2),
        home_team_name="Home FC", away_team_name="Away FC",
    )
    out_of_scope = Match(
        match_id="fd:other-competition:1", competition_id="XYZ",
        home_team_id="fd:home", away_team_id="fd:away",
        kickoff=now + timedelta(days=2),
        home_team_name="Home FC", away_team_name="Away FC",
    )
    store.upsert_matches([allowed, old, out_of_scope, other_provider])
    monkeypatch.setattr(api, "_path", lambda: database)
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")
    client = TestClient(api.app)
    upcoming = client.get("/api/v1/matches")
    finished = client.get("/api/v1/matches?include_finished=true")
    attempted_unfiltered = client.get("/api/v1/matches?upcoming_only=false")
    competitions = client.get("/api/v1/competitions")
    assert upcoming.status_code == 200
    assert [item["id"] for item in upcoming.json()["items"]] == ["fd:upcoming:1"]
    assert upcoming.json()["upcoming_only"] is True
    assert attempted_unfiltered.status_code == 200
    assert [item["id"] for item in attempted_unfiltered.json()["items"]] == ["fd:upcoming:1"]
    assert finished.status_code == 200
    assert [item["id"] for item in finished.json()["items"]] == ["fd:finished:1"]
    assert finished.json()["include_finished"] is True
    competition_items = competitions.json()["items"]
    assert len(competition_items) == 12
    by_code = {item["code"]: item for item in competition_items}
    assert by_code["PL"]["matches"] == 2
    assert by_code["PL"]["latest_kickoff"] is not None
    assert by_code["ELC"]["matches"] == 0
    assert competitions.json()["source"] == "football-data.org_free_tier"
