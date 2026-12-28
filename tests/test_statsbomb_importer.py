from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.public_datasets import PublicMatch, persist_public_matches
from ub200_intelligence.storage import SQLiteStore
from scripts.ingest_statsbomb_open_data import (
    _compact_lineups, _competition_targets, _event_stats, _utc_kickoff,
)


def test_event_stats_extracts_team_scoped_metrics_without_guessing():
    events = [
        {"type": {"name": "Shot"}, "team": {"name": "Home"},
         "shot": {"statsbomb_xg": 0.31, "outcome": {"name": "Goal"}}},
        {"type": {"name": "Shot"}, "team": {"name": "Away"},
         "shot": {"statsbomb_xg": 0.12, "outcome": {"name": "Saved"}}},
        {"type": {"name": "Pass"}, "team": {"name": "Home"},
         "pass": {"type": {"name": "Corner"}}},
        {"type": {"name": "Foul Committed"}, "team": {"name": "Away"},
         "foul_committed": {}},
        {"type": {"name": "Bad Behaviour"}, "team": {"name": "Away"},
         "bad_behaviour": {"card": {"name": "Yellow Card"}}},
        {"type": {"name": "Shot"}, "team": {"name": "Unknown"},
         "shot": {"statsbomb_xg": 0.9, "outcome": {"name": "Goal"}}},
    ]
    result = _event_stats(events, "Home", "Away")
    assert result["home_shots"] == 1
    assert result["away_shots"] == 1
    assert result["home_shots_on_target"] == 1
    assert result["away_shots_on_target"] == 1
    assert result["home_xg"] == 0.31
    assert result["away_xg"] == 0.12
    assert result["home_corners"] == 1
    assert result["away_fouls"] == 1
    assert result["away_yellow_cards"] == 1
    assert result["events_count"] == 6


def test_utc_kickoff_normalizes_naive_and_zulu_values():
    assert _utc_kickoff("2026-08-01", "15:30:00").isoformat() == "2026-08-01T15:30:00+00:00"
    assert _utc_kickoff("2026-08-01", "15:30:00Z").isoformat() == "2026-08-01T15:30:00+00:00"


def test_lineup_compaction_keeps_source_identity_and_positions():
    compact = _compact_lineups([{
        "team_id": 10, "team_name": "Home",
        "lineup": [{
            "player_id": 99, "player_name": "Player", "jersey_number": 7,
            "cards": [], "positions": [{"position_id": 1, "position": "Goalkeeper",
                                         "from": "00:00", "to": "90:00"}],
        }],
    }])
    assert compact[0]["team_id"] == 10
    assert compact[0]["players"][0]["player_id"] == 99
    assert compact[0]["players"][0]["positions"][0]["position"] == "Goalkeeper"


def test_statsbomb_advanced_stats_are_persisted_as_namespaced_research_data(tmp_path):
    store = SQLiteStore(tmp_path / "ub200.sqlite")
    match = Match(
        match_id="statsbomb:123", competition_id="statsbomb:2:27",
        home_team_id="public-team:home", away_team_id="public-team:away",
        kickoff=datetime(2026, 8, 1, 15, 30, tzinfo=timezone.utc),
        status="finished", home_score=1, away_score=0,
        home_team_name="Home", away_team_name="Away",
    )
    record = PublicMatch(
        match, "statsbomb-open-data", "https://example.test/events/123.json",
        stats={"home_xg": 1.2, "lineups_status": "available",
               "lineups": [{"team_name": "Home", "players": []}]},
        raw={"match_id": 123},
    )
    result = persist_public_matches(store, [record])
    assert result == {"matches": 1, "advanced_stats": 1}
    with store.connect() as con:
        row = con.execute(
            "SELECT provider,stats_json,raw_json FROM advanced_stats WHERE match_id=?",
            ("statsbomb:123",),
        ).fetchone()
    assert row["provider"] == "statsbomb-open-data"
    assert '"home_xg": 1.2' in row["stats_json"]
    assert '"lineups_status": "available"' in row["stats_json"]
    assert '"match_id": 123' in row["raw_json"]



def test_competition_targets_accept_current_flat_statsbomb_manifest():
    rows = _competition_targets([{
        "competition_id": 1267, "season_id": 107,
        "competition_name": "African Cup of Nations", "season_name": "2023",
    }])
    assert rows == [(1267, 107, "African Cup of Nations", "2023")]


def test_competition_targets_keep_legacy_nested_manifest_compatibility():
    rows = _competition_targets([{
        "competition_id": 16, "competition_name": "Champions League",
        "seasons": [{"season_id": 4, "season_name": "2018/2019"}],
    }])
    assert rows == [(16, 4, "Champions League", "2018/2019")]
