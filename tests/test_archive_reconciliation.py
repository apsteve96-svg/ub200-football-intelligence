from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.archive_reconciliation import reconcile_openfootball_records
from ub200_intelligence.providers.public_datasets import PublicMatch
from ub200_intelligence.storage import SQLiteStore


def _match(match_id, competition, home_id, away_id, kickoff, status="finished", hg=2, ag=1,
           home_name="Arsenal FC", away_name="Chelsea FC"):
    return Match(
        match_id, competition, home_id, away_id, kickoff, status, hg, ag,
        home_name, away_name,
    )


def test_reconciles_only_exact_unique_fd_teams_and_is_idempotent(tmp_path):
    store = SQLiteStore(tmp_path / "archive.sqlite")
    kickoff = datetime(2020, 8, 15, 15, tzinfo=timezone.utc)
    store.upsert_matches([
        _match("fd:old-a", "PL", "fd:1", "fd:2", kickoff,
               status="scheduled", hg=None, ag=None),
    ])
    source = PublicMatch(
        _match("openfootball:source-a", "openfootball:PL",
               "public-team:arsenal-fc", "public-team:chelsea-fc",
               kickoff, home_name="Arsenal FC", away_name="Chelsea FC"),
        "openfootball",
        "https://example.test/2020-21/en.1.json",
        raw={"team1": "Arsenal FC", "team2": "Chelsea FC"},
    )

    report = reconcile_openfootball_records(store, [source], season="2020-21")
    assert report["matched_existing"] == 1
    assert report["canonical_rows_written"] == 1
    with store.connect() as con:
        row = con.execute(
            "SELECT competition_id,home_team_id,away_team_id,status,home_score,away_score "
            "FROM matches WHERE match_id='fd:old-a'"
        ).fetchone()
    assert tuple(row) == ("PL", "fd:1", "fd:2", "finished", 2, 1)

    again = reconcile_openfootball_records(store, [source], season="2020-21")
    assert again["duplicate"] == 1
    assert again["imported"] == 0


def test_imports_historical_fixture_when_both_teams_are_exactly_known(tmp_path):
    store = SQLiteStore(tmp_path / "archive-new.sqlite")
    anchor = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store.upsert_matches([
        _match("fd:anchor", "PL", "fd:1", "fd:2", anchor),
    ])
    old_date = datetime(2019, 8, 10, 12, tzinfo=timezone.utc)
    source = PublicMatch(
        _match("openfootball:source-b", "openfootball:PL",
               "public-team:arsenal", "public-team:chelsea",
               old_date, home_name="Arsenal FC", away_name="Chelsea FC"),
        "openfootball",
        "https://example.test/2019-20/en.1.json",
        raw={"date": "2019-08-10"},
    )
    report = reconcile_openfootball_records(store, [source], season="2019-20")
    assert report["imported"] == 1
    with store.connect() as con:
        row = con.execute(
            "SELECT competition_id,home_team_id,away_team_id,home_score,away_score "
            "FROM matches WHERE match_id LIKE 'archive:openfootball:%'"
        ).fetchone()
    assert tuple(row) == ("PL", "fd:1", "fd:2", 2, 1)
    assert store.list_teams()["fd:1"] == "Arsenal FC"


def test_score_conflict_and_unknown_team_are_not_imported(tmp_path):
    store = SQLiteStore(tmp_path / "archive-conflict.sqlite")
    kickoff = datetime(2020, 8, 15, 15, tzinfo=timezone.utc)
    store.upsert_matches([
        _match("fd:old", "PL", "fd:1", "fd:2", kickoff, hg=0, ag=0),
    ])
    conflict = PublicMatch(
        _match("openfootball:conflict", "openfootball:PL",
               "public-team:arsenal", "public-team:chelsea",
               kickoff, hg=2, ag=1, home_name="Arsenal FC", away_name="Chelsea FC"),
        "openfootball", "https://example.test/conflict", raw={},
    )
    unknown = PublicMatch(
        _match("openfootball:unknown", "openfootball:PL",
               "public-team:unknown", "public-team:chelsea",
               kickoff, home_name="Unknown FC", away_name="Chelsea FC"),
        "openfootball", "https://example.test/unknown", raw={},
    )
    report = reconcile_openfootball_records(
        store, [conflict, unknown], season="2020-21"
    )
    assert report["score_conflict"] == 1
    assert report["unmatched_team"] == 1
    assert report["imported"] == 0


def test_ambiguous_fd_team_name_is_blocked(tmp_path):
    store = SQLiteStore(tmp_path / "archive-ambiguous.sqlite")
    kickoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store.upsert_matches([
        _match("fd:a", "PL", "fd:1", "fd:2", kickoff,
               home_name="United FC", away_name="Chelsea FC"),
        _match("fd:b", "BSA", "fd:3", "fd:4", kickoff,
               home_name="United FC", away_name="Other FC"),
    ])
    source = PublicMatch(
        _match("openfootball:amb", "openfootball:PL",
               "public-team:united", "public-team:chelsea",
               kickoff, home_name="United FC", away_name="Chelsea FC"),
        "openfootball", "https://example.test/ambiguous", raw={},
    )
    report = reconcile_openfootball_records(store, [source], season="2026-27")
    assert report["ambiguous_team"] == 1
    assert report["imported"] == 0


def test_adjacent_utc_date_candidate_is_reported_not_duplicated(tmp_path):
    store = SQLiteStore(tmp_path / "archive-date-mismatch.sqlite")
    canonical_day = datetime(2026, 12, 1, 23, tzinfo=timezone.utc)
    source_day = datetime(2026, 12, 2, 1, tzinfo=timezone.utc)
    store.upsert_matches([
        _match("fd:nearby", "PL", "fd:1", "fd:2", canonical_day),
    ])
    source = PublicMatch(
        _match("openfootball:nearby", "openfootball:PL",
               "public-team:arsenal", "public-team:chelsea",
               source_day, home_name="Arsenal FC", away_name="Chelsea FC"),
        "openfootball", "https://example.test/nearby", raw={},
    )
    report = reconcile_openfootball_records(store, [source], season="2026-27")
    assert report["date_mismatch"] == 1
    assert report["imported"] == 0
    assert report["competitions"]["PL"]["date_mismatch"] == 1


def test_uses_exact_public_team_identity_when_no_fd_identity_exists(tmp_path):
    store = SQLiteStore(tmp_path / "archive-public-team.sqlite")
    kickoff = datetime(2020, 8, 15, 15, tzinfo=timezone.utc)
    store.upsert_matches([
        _match(
            "public:anchor", "openfootball:PL",
            "public-team:montpellier-hsc", "public-team:as-monaco",
            kickoff, home_name="Montpellier HSC", away_name="AS Monaco",
        ),
    ])
    old_date = datetime(2019, 8, 10, 12, tzinfo=timezone.utc)
    source = PublicMatch(
        _match(
            "openfootball:historic", "openfootball:PL",
            "public-team:montpellier-hsc", "public-team:as-monaco",
            old_date, home_name="Montpellier HSC", away_name="AS Monaco",
        ),
        "openfootball",
        "https://example.test/2019-20/en.1.json",
        raw={"date": "2019-08-10"},
    )

    report = reconcile_openfootball_records(
        store, [source], season="2019-20"
    )

    assert report["imported"] == 1
    with store.connect() as con:
        row = con.execute(
            """SELECT home_team_id,away_team_id,home_team_id
               FROM matches WHERE match_id LIKE 'archive:openfootball:%'"""
        ).fetchone()
    assert tuple(row) == (
        "public-team:montpellier-hsc",
        "public-team:as-monaco",
        "public-team:montpellier-hsc",
    )


def test_fd_identity_takes_precedence_over_exact_public_team_identity(tmp_path):
    store = SQLiteStore(tmp_path / "archive-precedence.sqlite")
    kickoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store.upsert_matches([
        _match(
            "fd:anchor", "PL", "fd:1", "fd:2", kickoff,
            home_name="Arsenal FC", away_name="Chelsea FC",
        ),
        _match(
            "public:anchor", "openfootball:PL",
            "public-team:arsenal-fc", "public-team:chelsea-fc",
            kickoff, home_name="Arsenal FC", away_name="Chelsea FC",
        ),
    ])
    old_date = datetime(2019, 8, 10, 12, tzinfo=timezone.utc)
    source = PublicMatch(
        _match(
            "openfootball:precedence", "openfootball:PL",
            "public-team:arsenal-fc", "public-team:chelsea-fc",
            old_date, home_name="Arsenal FC", away_name="Chelsea FC",
        ),
        "openfootball",
        "https://example.test/2019-20/en.1.json",
        raw={"date": "2019-08-10"},
    )

    report = reconcile_openfootball_records(
        store, [source], season="2019-20"
    )

    assert report["imported"] == 1
    with store.connect() as con:
        row = con.execute(
            """SELECT home_team_id,away_team_id FROM matches
               WHERE match_id LIKE 'archive:openfootball:%'"""
        ).fetchone()
    assert tuple(row) == ("fd:1", "fd:2")
