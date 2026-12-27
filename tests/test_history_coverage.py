from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.history_coverage import TOP_FIVE, audit


def test_top_five_history_audit_uses_july_to_june_seasons(tmp_path):
    store = SQLiteStore(tmp_path / "coverage.db")
    rows = []
    for competition in TOP_FIVE:
        for year in range(2021, 2026):
            rows.append(Match(
                match_id=f"{competition}:{year}",
                competition_id=competition,
                home_team_id=f"{competition}:home",
                away_team_id=f"{competition}:away",
                kickoff=datetime(year, 9, 1, tzinfo=timezone.utc),
                status="finished",
                home_score=1,
                away_score=0,
                home_team_name="Home",
                away_team_name="Away",
            ))
    store.upsert_matches(rows)
    report = audit(store, min_seasons=5, min_matches=5)
    assert report["all_meet_minimum"] is True
    for competition in TOP_FIVE:
        assert report["competitions"][competition]["season_count"] == 5
        assert report["competitions"][competition]["finished_matches"] == 5


def test_top_five_history_audit_does_not_count_unfinished_or_other_leagues(tmp_path):
    store = SQLiteStore(tmp_path / "coverage-filter.db")
    store.upsert_matches([
        Match(
            match_id="PL:scheduled", competition_id="PL",
            home_team_id="fd:1", away_team_id="fd:2",
            kickoff=datetime(2026, 8, 1, tzinfo=timezone.utc),
            status="scheduled", home_team_name="A", away_team_name="B",
        ),
        Match(
            match_id="ELC:finished", competition_id="ELC",
            home_team_id="fd:3", away_team_id="fd:4",
            kickoff=datetime(2026, 8, 1, tzinfo=timezone.utc),
            status="finished", home_score=1, away_score=1,
            home_team_name="C", away_team_name="D",
        ),
    ])
    report = audit(store, min_seasons=1, min_matches=1)
    assert report["competitions"]["PL"]["finished_matches"] == 0
    assert "ELC" not in report["competitions"]
    assert report["all_meet_minimum"] is False


def test_top_five_audit_accepts_common_finished_status_aliases(tmp_path):
    store = SQLiteStore(tmp_path / "coverage-statuses.db")
    store.upsert_matches([
        Match(
            match_id=f"PL:{status}", competition_id="PL",
            home_team_id=f"home:{status}", away_team_id=f"away:{status}",
            kickoff=datetime(2025, 9, 1, tzinfo=timezone.utc),
            status=status, home_score=2, away_score=1,
            home_team_name="Home", away_team_name="Away",
        )
        for status in ("FT", "AET", "PEN")
    ])
    report = audit(store, min_seasons=1, min_matches=3)
    assert report["competitions"]["PL"]["finished_matches"] == 3
    assert report["all_meet_minimum"] is False


def test_champions_league_coverage_is_audited_separately_from_domestic_top_five(tmp_path):
    store = SQLiteStore(tmp_path / "ucl-coverage.db")
    rows = []
    for year in range(2021, 2026):
        for index in range(60):
            rows.append(Match(
                match_id=f"CL:{year}:{index}", competition_id="CL",
                home_team_id=f"CL:home:{index}", away_team_id=f"CL:away:{index}",
                kickoff=datetime(year, 10, 1, tzinfo=timezone.utc),
                status="FT", home_score=2, away_score=1,
                home_team_name="Home", away_team_name="Away",
            ))
    store.upsert_matches(rows)
    report = audit(store, min_seasons=1, min_matches=1, include_ucl=True,
                   ucl_min_seasons=5, ucl_min_matches=300)
    assert report["competitions"]["CL"]["finished_matches"] == 300
    assert report["competitions"]["CL"]["season_count"] == 5
    assert report["competitions"]["CL"]["meets_minimum"] is True


def test_champions_league_is_not_silently_counted_as_a_domestic_league(tmp_path):
    store = SQLiteStore(tmp_path / "ucl-separate.db")
    store.upsert_matches([Match(
        match_id="CL:one", competition_id="CL", home_team_id="h", away_team_id="a",
        kickoff=datetime(2025, 10, 1, tzinfo=timezone.utc), status="FT",
        home_score=1, away_score=0, home_team_name="Home", away_team_name="Away",
    )])
    report = audit(store, min_seasons=1, min_matches=1)
    assert "CL" not in report["competitions"]
    assert report["all_meet_minimum"] is False
