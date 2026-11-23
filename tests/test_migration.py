import sqlite3

from ub200_intelligence.migration import import_lassiprono, import_pronos_engine
from ub200_intelligence.storage import SQLiteStore


def test_import_lassiprono_matches_and_standings_only(tmp_path):
    source = tmp_path / "lassiprono.db"
    with sqlite3.connect(source) as con:
        con.executescript("""
        CREATE TABLE matches (
          id INTEGER PRIMARY KEY, competition_code TEXT, competition_name TEXT,
          season_id INTEGER, utc_date TEXT, status TEXT, matchday INTEGER, stage TEXT,
          home_id INTEGER, home_name TEXT, away_id INTEGER, away_name TEXT,
          home_score INTEGER, away_score INTEGER, updated_at TEXT
        );
        CREATE TABLE standings (
          competition_code TEXT, season_id INTEGER, team_id INTEGER, team_name TEXT,
          position INTEGER, played INTEGER, won INTEGER, drawn INTEGER, lost INTEGER,
          goals_for INTEGER, goals_against INTEGER, points INTEGER, updated_at TEXT,
          PRIMARY KEY(competition_code, season_id, team_id)
        );
        CREATE TABLE users (telegram_user_id INTEGER PRIMARY KEY, username TEXT);
        INSERT INTO matches VALUES
          (44, 'PL', 'Premier League', 2026, '2026-11-01T15:00:00Z', 'FINISHED',
           10, 'REGULAR', 1, 'Arsenal', 2, 'Chelsea', 2, 0, '2026-11-01T18:00:00Z');
        INSERT INTO standings VALUES ('PL', 2026, 1, 'Arsenal', 1, 10, 8, 1, 1, 20, 5, 25, '2026-11-02T00:00:00Z');
        INSERT INTO users VALUES (123, 'private-user');
        """)
    store = SQLiteStore(tmp_path / "new.db")
    result = import_lassiprono(source, store)
    assert result == {"matches": 1, "standings": 1, "market_snapshots": 0, "news_evidence": 0, "advanced_stats": 0}
    assert store.count_matches("PL") == 1
    assert store.list_teams() == {"fd:1": "Arsenal", "fd:2": "Chelsea"}
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM standings").fetchone()[0] == 1
        assert con.execute("SELECT name FROM sqlite_master WHERE name='users'").fetchone() is None


def test_import_pronos_engine_preserves_provider_prefix(tmp_path):
    source = tmp_path / "pronos.db"
    with sqlite3.connect(source) as con:
        con.executescript("""
        CREATE TABLE matches (
          match_id TEXT PRIMARY KEY, source TEXT, league TEXT, season INTEGER,
          matchday INTEGER, utc_date TEXT, status TEXT, home_id INTEGER, home TEXT,
          away_id INTEGER, away TEXT, hg INTEGER, ag INTEGER, hthg INTEGER, htag INTEGER,
          updated REAL
        );
        INSERT INTO matches VALUES
          ('fd:55', 'fd', 'PL', 2026, 11, '2026-11-05T19:00:00Z', 'FINISHED',
           1, 'Arsenal', 2, 'Chelsea', 1, 1, 0, 1, 1.0);
        """)
    store = SQLiteStore(tmp_path / "new.db")
    result = import_pronos_engine(source, store)
    assert result == {"matches": 1, "standings": 0, "market_snapshots": 0, "news_evidence": 0, "advanced_stats": 0}
    with store.connect() as con:
        row = con.execute("SELECT match_id, home_team_id FROM matches").fetchone()
    assert row["match_id"] == "fd:55"
    assert row["home_team_id"] == "fd:1"
