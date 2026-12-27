from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.specialist_runtime import run_specialist_cycle
from ub200_intelligence.storage import SQLiteStore


def test_specialist_cycle_persists_forecasts_and_exposes_evidence(tmp_path):
    now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
    store = SQLiteStore(tmp_path / "specialists.sqlite")
    history = []
    for index in range(10):
        kickoff = now - timedelta(days=index + 1)
        history.append(Match(
            match_id=f"history-home-{index}", competition_id="PL",
            home_team_id="HOME", away_team_id=f"HOPP{index}",
            kickoff=kickoff, status="finished",
            home_score=2, away_score=0,
            home_team_name="Home", away_team_name=f"Home Opponent {index}",
        ))
        history.append(Match(
            match_id=f"history-away-{index}", competition_id="PL",
            home_team_id=f"AOPP{index}", away_team_id="AWAY",
            kickoff=kickoff, status="finished",
            home_score=0, away_score=1,
            home_team_name=f"Away Opponent {index}", away_team_name="Away",
        ))
    upcoming = Match(
        match_id="fixture-1", competition_id="PL",
        home_team_id="HOME", away_team_id="AWAY",
        kickoff=now + timedelta(hours=12), status="timed",
        home_team_name="Home", away_team_name="Away",
    )
    store.upsert_matches([*history, upcoming])

    report = run_specialist_cycle(
        store, now=now, lookahead_hours=72,
        minimum_fixtures=200, minimum_validation_fixtures=200,
    )

    assert report["issued_forecast_rows"] >= 3
    with store.connect() as con:
        rows = con.execute(
            "SELECT analyst,issued_at,outcome,evidence_matches "
            "FROM specialist_forecasts WHERE match_id='fixture-1'"
        ).fetchall()
    assert {row["analyst"] for row in rows} >= {"form", "defence", "venue"}
    assert all(row["outcome"] is None for row in rows)
    assert all(row["evidence_matches"] >= 5 for row in rows)
    assert report["consensus"]["activation_status"] == "blocked_insufficient_evidence"
