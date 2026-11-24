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
    assert result == {"matches": 1, "standings": 1, "market_snapshots": 0, "news_evidence": 0, "advanced_stats": 0, "team_stat_snapshots": 0, "legacy_archive_records": 0}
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
        CREATE TABLE odds_events (
          event_id TEXT PRIMARY KEY, league TEXT, commence TEXT, home TEXT, away TEXT, match_id TEXT
        );
        CREATE TABLE odds_snapshots (
          ts REAL, event_id TEXT, market TEXT, outcome TEXT, point REAL,
          best REAL, avg REAL, fair REAL, n INTEGER
        );
        INSERT INTO odds_events VALUES ('ev1','PL','2026-11-05T19:00:00Z','Arsenal','Chelsea','fd:55');
        INSERT INTO odds_snapshots VALUES (1793905200,'ev1','h2h','H',0,2.1,2.0,0.48,4);
        CREATE TABLE online_news (
          id TEXT PRIMARY KEY, source TEXT, published REAL, title TEXT, link TEXT,
          query_team_id INTEGER, query_team TEXT, mentioned_team_id INTEGER, mentioned_team TEXT,
          status TEXT, relevance REAL, collected_ts REAL
        );
        INSERT INTO online_news VALUES (
          'news1','BBC Sport',1793900000,'Arsenal injury update',
          'https://example.test/news',1,'Arsenal',1,'Arsenal','out',1.0,1793905200
        );
        CREATE TABLE news (
          id TEXT PRIMARY KEY, seen REAL, published REAL, source TEXT, title TEXT,
          link TEXT, team_id INTEGER, team TEXT, player TEXT, status TEXT,
          severity INTEGER, method TEXT
        );
        CREATE TABLE match_features (match_id TEXT PRIMARY KEY, form REAL, feature_quality REAL);
        INSERT INTO match_features VALUES ('fd:55', 0.72, 0.91);
        CREATE TABLE predictions (ts REAL, match_id TEXT, p_h REAL, p_d REAL, p_a REAL);
        INSERT INTO predictions VALUES (1793905200, 'fd:55', 0.5, 0.25, 0.25);
        CREATE TABLE picks (ts REAL, match_id TEXT, market TEXT, outcome TEXT, odds REAL);
        INSERT INTO picks VALUES (1793905200, 'fd:55', '1X2', 'H', 2.1);
        CREATE TABLE evals (match_id TEXT, ts REAL, w INTEGER);
        INSERT INTO evals VALUES ('fd:55', 1793905200, 1);
        CREATE TABLE tips (match_id TEXT, kind TEXT, tip TEXT, prob REAL);
        INSERT INTO tips VALUES ('fd:55', '1X2', 'Home win', 0.5);
        INSERT INTO news VALUES (
          'legacy-news-2',1793905200,1793900000,'GoogleActus',
          'Arsenal reported injury update','https://example.test/legacy-news',
          1,'Arsenal','Player A','out',2,'gemini'
        );
        CREATE TABLE advanced_match_stats (
          match_id TEXT, provider TEXT, provider_fixture_id TEXT, league TEXT, utc_date TEXT,
          collected_ts REAL, raw_json TEXT, shots INTEGER, xg REAL,
          PRIMARY KEY(match_id, provider)
        );
        INSERT INTO advanced_match_stats VALUES (
          'fd:55','understat','55','PL','2026-11-05T19:00:00Z',
          1793905200,'{}',14,1.8
        );
        CREATE TABLE team_stats_daily (
          team_id INTEGER, team_name TEXT, league TEXT, as_of_utc TEXT, as_of_ts REAL,
          window_matches INTEGER, matches_played INTEGER, goals_for_avg REAL,
          PRIMARY KEY(team_id, as_of_ts, window_matches)
        );
        INSERT INTO team_stats_daily VALUES (
          1,'Arsenal','PL','2026-11-04T00:00:00Z',1793750400,10,10,1.9
        );
        """)
    store = SQLiteStore(tmp_path / "new.db")
    result = import_pronos_engine(source, store)
    assert import_pronos_engine(source, store) == result
    assert result == {"matches": 1, "standings": 0, "market_snapshots": 1, "news_evidence": 2, "advanced_stats": 1, "team_stat_snapshots": 1, "legacy_archive_records": 5}
    with store.connect() as con:
        row = con.execute("SELECT match_id, home_team_id FROM matches").fetchone()
    assert row["match_id"] == "fd:55"
    assert row["home_team_id"] == "fd:1"
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0] == 1
        news = con.execute("SELECT subject_id, status, source_name FROM evidence WHERE source_name='BBC Sport'").fetchone()
        assert tuple(news) == ("fd:1", "reported", "BBC Sport")
        assert con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM legacy_archive_records").fetchone()[0] == 5
        archived = con.execute(
            "SELECT payload_json FROM legacy_archive_records WHERE dataset='match_features'"
        ).fetchone()[0]
        assert '"feature_quality": 0.91' in archived
        legacy_news = con.execute(
            "SELECT details_json FROM evidence WHERE source_name='GoogleActus'"
        ).fetchone()[0]
        assert '"legacy_status": "out"' in legacy_news
        assert '"legacy_method": "gemini"' in legacy_news
        stats = con.execute("SELECT stats_json FROM advanced_stats").fetchone()[0]
        assert '"xg": 1.8' in stats
        team_stats = con.execute("SELECT stats_json FROM team_stat_snapshots").fetchone()[0]
        assert '"goals_for_avg": 1.9' in team_stats
