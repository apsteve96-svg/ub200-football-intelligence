from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore


def test_load_advanced_history_normalizes_typed_sportmonks_stats(tmp_path):
    store = SQLiteStore(tmp_path / "advanced.sqlite")
    kickoff = datetime(2026, 12, 1, 20, tzinfo=timezone.utc)
    match = Match(
        match_id="fixture-1", competition_id="PL", home_team_id="team-a",
        away_team_id="team-b", kickoff=kickoff, status="finished",
        home_score=2, away_score=1, home_team_name="Arsenal",
        away_team_name="Chelsea",
    )
    store.upsert_matches([match])
    store.upsert_advanced_stats([{
        "match_id": "fixture-1", "provider": "sportmonks",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "stats": {"statistics": [
            {"location": "home", "type": {"name": "Expected Goals"}, "data": {"value": 2.15}},
            {"location": "away", "type": {"name": "Expected Goals"}, "data": {"value": 0.72}},
            {"location": "home", "type": {"name": "Shots Total"}, "data": {"value": 14}},
            {"location": "away", "type": {"name": "Shots on Target"}, "data": {"value": 3}},
            {"location": "home", "type": {"name": "Corner Kicks"}, "data": {"value": 6}},
            {"location": "away", "type": {"name": "Yellow Cards"}, "data": {"value": 2}},
        ]},
    }])

    rows = store.load_advanced_history(
        ["team-a", "team-b"], before=kickoff + timedelta(days=1)
    )
    assert len(rows) == 1
    assert rows[0].home_xg == 2.15
    assert rows[0].away_xg == 0.72
    assert rows[0].home_shots == 14
    assert rows[0].away_shots_on_target == 3
    assert rows[0].home_corners == 6
    assert rows[0].away_yellow_cards == 2


def test_load_advanced_history_excludes_target_and_future_matches(tmp_path):
    store = SQLiteStore(tmp_path / "advanced.sqlite")
    kickoff = datetime(2026, 12, 1, 20, tzinfo=timezone.utc)
    matches = [
        Match(
            match_id=f"fixture-{index}", competition_id="PL",
            home_team_id="team-a", away_team_id=f"opponent-{index}",
            kickoff=kickoff + timedelta(days=offset), status="finished",
            home_score=1, away_score=0,
        )
        for index, offset in enumerate((0, 2))
    ]
    store.upsert_matches(matches)
    for match in matches:
        store.upsert_advanced_stats([{
            "match_id": match.match_id, "provider": "sportmonks",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "stats": {"home_xg": 1.1, "away_xg": 0.4},
        }])
    rows = store.load_advanced_history(["team-a"], before=kickoff + timedelta(days=1))
    assert rows == []
