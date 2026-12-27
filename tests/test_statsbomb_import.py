"""Focused correctness tests for the StatsBomb research importer."""
import sys
from pathlib import Path

# The project config intentionally exposes only src/ as pytest's python path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.ingest_statsbomb_open_data import _compact_lineups, _event_stats


def test_statsbomb_shots_on_target_excludes_woodwork_and_blocked():
    events = [
        {"team": {"name": "Home"}, "type": {"name": "Shot"},
         "shot": {"statsbomb_xg": 0.25, "outcome": {"name": "Goal"}}},
        {"team": {"name": "Home"}, "type": {"name": "Shot"},
         "shot": {"statsbomb_xg": 0.10, "outcome": {"name": "Saved"}}},
        {"team": {"name": "Away"}, "type": {"name": "Shot"},
         "shot": {"statsbomb_xg": 0.04, "outcome": {"name": "Post"}}},
        {"team": {"name": "Away"}, "type": {"name": "Shot"},
         "shot": {"statsbomb_xg": 0.02, "outcome": {"name": "Blocked"}}},
        {"team": {"name": "Away"}, "type": {"name": "Shot"},
         "shot": {"statsbomb_xg": 0.08, "outcome": {"name": "Saved To Post"}}},
    ]
    stats = _event_stats(events, "Home", "Away")
    assert stats["home_shots"] == 2
    assert stats["home_shots_on_target"] == 2
    assert stats["home_xg"] == 0.35
    assert stats["away_shots"] == 3
    assert stats["away_shots_on_target"] == 1


def test_statsbomb_corners_fouls_and_cards_are_counted_by_team():
    events = [
        {"team": {"name": "Home"}, "type": {"name": "Pass"},
         "pass": {"type": {"name": "Corner"}}},
        {"team": {"name": "Away"}, "type": {"name": "Foul Committed"},
         "foul_committed": {}},
        {"team": {"name": "Away"}, "type": {"name": "Bad Behaviour"},
         "bad_behaviour": {"card": {"name": "Yellow Card"}}},
        {"team": {"name": "Home"}, "type": {"name": "Bad Behaviour"},
         "bad_behaviour": {"card": {"name": "Red Card"}}},
    ]
    stats = _event_stats(events, "Home", "Away")
    assert stats["home_corners"] == 1
    assert stats["home_red_cards"] == 1
    assert stats["away_fouls"] == 1
    assert stats["away_yellow_cards"] == 1


def test_statsbomb_lineups_preserve_players_and_positions():
    rows = _compact_lineups([
        {"team_id": 1, "team_name": "Home", "lineup": [
            {"player_id": 10, "player_name": "Player One", "jersey_number": 9,
             "positions": [{"position_id": 24, "position": "Center Forward",
                            "from": "0:00", "to": "90:00"}]}
        ]}
    ])
    assert rows[0]["team_name"] == "Home"
    assert rows[0]["players"][0]["player_name"] == "Player One"
    assert rows[0]["players"][0]["positions"][0]["position_id"] == 24
