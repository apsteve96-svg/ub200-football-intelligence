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
    rows = store.load_advanced_history(["team-a"], before=kickoff)
    assert rows == []


def test_load_advanced_history_bridges_unique_exact_provider_team_identity(tmp_path):
    store = SQLiteStore(tmp_path / "identity.sqlite")
    kickoff = datetime(2026, 12, 1, 20, tzinfo=timezone.utc)
    provider_match = Match(
        "fd:reference", "PL", "fd:arsenal", "fd:chelsea", kickoff,
        status="finished", home_score=0, away_score=0,
        home_team_name="Arsenal FC", away_team_name="Chelsea FC",
    )
    public_match = Match(
        "openmatchday:reference", "openmatchday:ENG_1_premier-league",
        "public-team:arsenal", "public-team:chelsea", kickoff - timedelta(days=7),
        status="finished", home_score=2, away_score=1,
        home_team_name="Arsenal FC", away_team_name="Chelsea FC",
    )
    store.upsert_matches([provider_match, public_match])
    store.upsert_advanced_stats([{
        "match_id": public_match.match_id, "provider": "openmatchday",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "stats": {"home_xg": 1.8, "away_xg": 0.7},
    }])

    rows = store.load_advanced_history(["fd:arsenal", "fd:chelsea"], before=kickoff)
    assert len(rows) == 1
    assert rows[0].home_team_id == "fd:arsenal"
    assert rows[0].away_team_id == "fd:chelsea"
    assert rows[0].home_xg == 1.8


def test_load_advanced_history_refuses_ambiguous_team_identity(tmp_path):
    store = SQLiteStore(tmp_path / "ambiguous.sqlite")
    kickoff = datetime(2026, 12, 1, 20, tzinfo=timezone.utc)
    matches = [
        Match(
            "fd:arsenal", "PL", "fd:arsenal", "fd:other", kickoff,
            status="finished", home_score=1, away_score=0,
            home_team_name="Arsenal FC", away_team_name="Other FC",
        ),
        Match(
            "public:arsenal-a", "public:A", "public:arsenal-a", "public:x",
            kickoff - timedelta(days=7), status="finished", home_score=2, away_score=0,
            home_team_name="Arsenal FC", away_team_name="X FC",
        ),
        Match(
            "public:arsenal-b", "public:B", "public:arsenal-b", "public:y",
            kickoff - timedelta(days=8), status="finished", home_score=1, away_score=0,
            home_team_name="Arsenal FC", away_team_name="Y FC",
        ),
    ]
    store.upsert_matches(matches)
    store.upsert_advanced_stats([{
        "match_id": "public:arsenal-a", "provider": "openmatchday",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "stats": {"home_xg": 2.0, "away_xg": 0.2},
    }])
    rows = store.load_advanced_history(["fd:arsenal"], before=kickoff)
    assert rows == []

def test_load_calibration_history_uses_only_prior_pre_kickoff_raw_probabilities(tmp_path):
    store = SQLiteStore(tmp_path / "calibration.sqlite")
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    matches = []
    for index in range(102):
        kickoff = start + timedelta(days=index)
        matches.append(Match(
            match_id=f"cal-{index}", competition_id="PL",
            home_team_id="home", away_team_id=f"away-{index}",
            kickoff=kickoff, status="finished",
            home_score=2 if index % 2 == 0 else 0,
            away_score=0 if index % 2 == 0 else 1,
        ))
    other_competition = Match(
        match_id="cal-pd", competition_id="PD",
        home_team_id="home-pd", away_team_id="away-pd",
        kickoff=start + timedelta(days=102), status="finished",
        home_score=0, away_score=1,
    )
    future = Match(
        match_id="cal-future", competition_id="PL",
        home_team_id="home", away_team_id="future-away",
        kickoff=start + timedelta(days=103), status="finished",
        home_score=1, away_score=0,
    )
    store.upsert_matches([*matches, other_competition, future])
    # Simulate result ingestion shortly after each fixture, before the target cutoff.
    with store.connect() as con:
        for match in [*matches, other_competition]:
            con.execute(
                "UPDATE matches SET updated_at=? WHERE match_id=?",
                ((match.kickoff + timedelta(hours=3)).isoformat(), match.match_id),
            )
    for index, match in enumerate(matches):
        generated = match.kickoff - timedelta(hours=2)
        payload = {
            "home_win": 0.60, "draw": 0.20, "away_win": 0.20,
            "raw_home_win": 0.70, "raw_draw": 0.20, "raw_away_win": 0.10,
        }
        if index == 101:
            generated = match.kickoff + timedelta(minutes=1)
        store.upsert_model_prediction(
            match.match_id, "model-v1", generated.isoformat(),
            1.4, 0.8, payload,
        )
    store.upsert_model_prediction(
        other_competition.match_id, "model-v1",
        (other_competition.kickoff - timedelta(hours=2)).isoformat(),
        1.4, 0.8, {"home_win": 0.2, "draw": 0.2, "away_win": 0.6},
    )
    store.upsert_model_prediction(
        future.match_id, "model-v1",
        (future.kickoff - timedelta(hours=2)).isoformat(),
        1.4, 0.8, {"home_win": 0.7, "draw": 0.2, "away_win": 0.1},
    )

    pd_history = store.load_calibration_history(
        "model-v1", before=start + timedelta(days=103), limit=100,
        competition_id="PD",
    )
    assert len(pd_history) == 1
    assert pd_history[0][0] == (0.2, 0.2, 0.6)

    history = store.load_calibration_history(
        "model-v1", before=start + timedelta(days=103), limit=100
    )
    assert len(history) == 100
    assert history[0][0] == (0.7, 0.2, 0.1)
    assert history[-1][1] in (0, 1, 2)

