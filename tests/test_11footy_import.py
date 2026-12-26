import importlib.util
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore

SPEC = importlib.util.spec_from_file_location(
    "import_11footy_advanced",
    Path(__file__).parents[1] / "scripts" / "import_11footy_advanced.py",
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
import_11footy = MODULE.import_11footy


def _source_db(path, *, license_name="CC BY-NC 4.0", kickoff_precision="minute", kickoff="2026-11-01T15:00:00Z"):
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE format_version (
      version TEXT, dataset TEXT, part TEXT, scope TEXT, built_at TEXT, licence TEXT
    );
    CREATE TABLE teams (team_id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE matches (
      match_id INTEGER PRIMARY KEY, competition_code TEXT, kickoff_utc TEXT,
      kickoff_precision TEXT, status TEXT, home_team_id INTEGER, away_team_id INTEGER,
      home_goals INTEGER, away_goals INTEGER
    );
    CREATE TABLE match_team_statistics (
      match_id INTEGER, team_id INTEGER, layer TEXT, shots INTEGER,
      shots_on_target INTEGER, corners INTEGER, fouls INTEGER,
      yellow_cards INTEGER, red_cards INTEGER
    );
    CREATE TABLE shots (match_id INTEGER, team_id INTEGER, xg REAL);
    CREATE TABLE player_match_event_counts (match_id INTEGER, team_id INTEGER, big_chances INTEGER);
    CREATE TABLE match_events (
      match_id INTEGER, team_id INTEGER, related_team_id INTEGER,
      minute INTEGER, added_minute INTEGER, kind TEXT, layer TEXT, period INTEGER
    );
    """)
    con.execute(
        "INSERT INTO format_version VALUES (?,?,?,?,?,?)",
        ("VDF 1", "11footy", "england/premier-league", "PL", "2026-11-10T00:00:00Z", license_name),
    )
    con.executemany("INSERT INTO teams VALUES (?,?)", [(1, "Arsenal"), (2, "Chelsea")])
    con.execute(
        "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?)",
        (101, "PL", kickoff, kickoff_precision, "played", 1, 2, 2, 1),
    )
    con.executemany(
        "INSERT INTO match_team_statistics VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (101, 1, "report", 15, 6, 7, 10, 1, 0),
            (101, 2, "report", 8, 3, 2, 13, 2, 0),
        ],
    )
    con.executemany(
        "INSERT INTO shots VALUES (?,?,?)",
        [(101, 1, 0.22), (101, 1, 0.31), (101, 2, 0.44)],
    )
    con.executemany(
        "INSERT INTO player_match_event_counts VALUES (?,?,?)",
        [(101, 1, 2), (101, 1, 1), (101, 2, 1)],
    )
    con.executemany(
        "INSERT INTO match_events VALUES (?,?,?,?,?,?,?,?)",
        [
            (101, 1, None, 12, 0, "goal", "summary", 1),
            (101, 1, None, 12, 0, "goal", "correction", 1),
            (101, 2, None, 45, 2, "goal", "correction", 1),
        ],
    )
    con.commit()
    con.close()


def _target_db(path):
    store = SQLiteStore(path)
    store.upsert_matches([
        Match(
            match_id="fd:historical-anchor", competition_id="PL",
            home_team_id="fd:arsenal", away_team_id="fd:chelsea",
            kickoff=datetime(2026, 10, 1, tzinfo=timezone.utc),
            status="finished", home_score=1, away_score=0,
            home_team_name="Arsenal", away_team_name="Chelsea",
        )
    ])
    return store


def test_imports_11footy_stats_without_contaminating_score_history(tmp_path):
    source = tmp_path / "11footy.db"
    target = tmp_path / "ub200.db"
    _source_db(source)
    store = _target_db(target)

    report = import_11footy(
        source, target, competition_code="PL", release_tag="11footy-test"
    )

    assert report["counts"]["advanced_matches_imported"] == 1
    assert report["field_coverage"]["home_xg"] == 1
    # Imported advanced-only rows use a separate competition namespace.
    assert len(store.load_history("PL", before=datetime(2026, 12, 1, tzinfo=timezone.utc))) == 1
    rows = store.load_advanced_history(
        ["fd:arsenal", "fd:chelsea"],
        before=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    imported = next(row for row in rows if row.kickoff.month == 11)
    assert imported.home_xg == pytest.approx(0.53)
    assert imported.away_xg == pytest.approx(0.44)
    assert imported.home_shots == 15
    assert imported.away_corners == 2
    assert imported.home_big_chances == 3
    assert imported.home_goal_minutes == (12,)
    assert imported.away_goal_minutes == (47,)


def test_importer_rejects_non_11footy_or_noncommercial_license(tmp_path):
    source = tmp_path / "wrong-license.db"
    target = tmp_path / "target.db"
    _source_db(source, license_name="CC BY 4.0")
    _target_db(target)
    with pytest.raises(ValueError, match="unexpected 11footy licence"):
        import_11footy(source, target, competition_code="PL", release_tag="test")


def test_importer_abstains_on_ambiguous_team_name(tmp_path):
    source = tmp_path / "11footy.db"
    target = tmp_path / "ub200.db"
    _source_db(source)
    store = _target_db(target)
    store.upsert_matches([
        Match(
            match_id="other:arsenal", competition_id="OTHER",
            home_team_id="other:arsenal", away_team_id="other:x",
            kickoff=datetime(2026, 9, 1, tzinfo=timezone.utc),
            status="finished", home_score=0, away_score=0,
            home_team_name="Arsenal", away_team_name="Other",
        )
    ])
    report = import_11footy(
        source, target, competition_code="PL", release_tag="test"
    )
    assert report["counts"]["unmapped_team_match"] == 1
    assert report["counts"].get("advanced_matches_imported", 0) == 0


def test_date_precision_source_match_reuses_same_day_target_to_prevent_leakage(tmp_path):
    source = tmp_path / "11footy-date.db"
    target = tmp_path / "ub200-date.db"
    _source_db(source, kickoff_precision="date", kickoff="2026-11-01T00:00:00Z")
    store = _target_db(target)
    store.upsert_matches([
        Match(
            match_id="fd:same-day-target", competition_id="PL",
            home_team_id="fd:arsenal", away_team_id="fd:chelsea",
            kickoff=datetime(2026, 11, 1, 15, tzinfo=timezone.utc),
            status="finished", home_score=2, away_score=1,
            home_team_name="Arsenal", away_team_name="Chelsea",
        )
    ])

    report = import_11footy(
        source, target, competition_code="PL", release_tag="11footy-test"
    )

    assert report["counts"].get("advanced_only_match_rows", 0) == 0
    rows = store.load_advanced_history(
        ["fd:arsenal", "fd:chelsea"],
        before=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    same_day = [row for row in rows if row.kickoff.date().isoformat() == "2026-11-01"]
    assert len(same_day) == 1
    assert same_day[0].kickoff.hour == 15


def test_team_name_canonicalization_handles_known_exact_club_wrappers():
    key = MODULE._team_key
    assert key("Arsenal") == key("Arsenal FC")
    assert key("Manchester City") == key("Manchester City FC")
    assert key("FC Bayern München") == key("Bayern Munich")
    assert key("1. FC Köln") == key("FC Cologne")
    assert key("Bayer 04 Leverkusen") == key("Bayer Leverkusen")
    assert key("FC Internazionale Milano") == key("Internazionale")


def test_indexed_fixture_matching_respects_kickoff_precision():
    index = {
        ("fd:arsenal", "fd:chelsea"): [
            (datetime(2026, 11, 1, 15, tzinfo=timezone.utc), "fd:match-1")
        ]
    }
    assert MODULE._find_indexed_match(
        index, "fd:arsenal", "fd:chelsea",
        datetime(2026, 11, 1, 0, tzinfo=timezone.utc), "date",
    ) == "fd:match-1"
    assert MODULE._find_indexed_match(
        index, "fd:arsenal", "fd:chelsea",
        datetime(2026, 11, 1, 0, tzinfo=timezone.utc), "minute",
    ) is None



def test_11footy_report_validator_rejects_zero_paired_xg_coverage(tmp_path):
    import json
    import importlib.util

    validator_path = Path(__file__).parents[1] / "scripts" / "validate_11footy_backtest.py"
    spec = importlib.util.spec_from_file_location("validate_11footy_backtest", validator_path)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)

    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        (tmp_path / f"import-{competition}.json").write_text(json.dumps({
            "source": "11footy",
            "counts": {"advanced_matches_imported": 100},
            "field_coverage": {"home_xg": 50, "away_xg": 50},
        }), encoding="utf-8")
    report = tmp_path / "backtest.json"
    report.write_text(json.dumps({
        "reports": [{"advanced_coverage_predictions": 0}]
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="no evaluated prediction"):
        validator.validate_reports(tmp_path, report)


def test_11footy_report_validator_accepts_real_paired_xg_coverage(tmp_path):
    import json
    import importlib.util

    validator_path = Path(__file__).parents[1] / "scripts" / "validate_11footy_backtest.py"
    spec = importlib.util.spec_from_file_location("validate_11footy_backtest", validator_path)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)

    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        (tmp_path / f"import-{competition}.json").write_text(json.dumps({
            "source": "11footy",
            "counts": {"advanced_matches_imported": 100},
            "field_coverage": {"home_xg": 50, "away_xg": 50},
        }), encoding="utf-8")
    report = tmp_path / "backtest.json"
    report.write_text(json.dumps({
        "reports": [{"advanced_coverage_predictions": 17}]
    }), encoding="utf-8")

    result = validator.validate_reports(tmp_path, report)
    assert result["predictions_with_paired_xg_history"] == 17
    assert result["advanced_matches_imported"] == 500



def test_11footy_report_validator_rejects_one_sided_xg_coverage(tmp_path):
    import json
    import importlib.util

    validator_path = Path(__file__).parents[1] / "scripts" / "validate_11footy_backtest.py"
    spec = importlib.util.spec_from_file_location("validate_11footy_backtest", validator_path)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)

    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        (tmp_path / f"import-{competition}.json").write_text(json.dumps({
            "source": "11footy",
            "counts": {"advanced_matches_imported": 100},
            "field_coverage": {"home_xg": 50, "away_xg": 0},
        }), encoding="utf-8")
    report = tmp_path / "backtest.json"
    report.write_text(json.dumps({
        "reports": [{"advanced_coverage_predictions": 1}]
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="incomplete paired match-level xG"):
        validator.validate_reports(tmp_path, report)
