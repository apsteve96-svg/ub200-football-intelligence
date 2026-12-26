from datetime import date, datetime, timedelta, timezone

import pytest

from ub200_intelligence.domain import Evidence, EvidenceStatus, EvidenceType, Match
from ub200_intelligence.providers.football_data import FootballDataClient, ProviderError
from ub200_intelligence.storage import SQLiteStore


class Response:
    status_code = 200
    def __init__(self, payload):
        self.payload = payload
    def json(self):
        return self.payload


class Session:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = Response(self.payload)
        response.status_code = self.status
        return response


def test_provider_normalizes_fixture_and_scores():
    session = Session({"matches": [{
        "id": 77, "utcDate": "2026-11-24T19:00:00Z", "status": "FINISHED",
        "homeTeam": {"id": 1}, "awayTeam": {"id": 2},
        "score": {"fullTime": {"home": 2, "away": 1}},
    }]})
    client = FootballDataClient("secret", session=session)
    matches = client.get_matches("PL", date_from=date(2026, 11, 24), date_to=date(2026, 11, 25))
    assert len(matches) == 1
    assert matches[0].match_id == "fd:77"
    assert matches[0].home_score == 2
    assert session.calls[0][1]["headers"]["X-Auth-Token"] == "secret"


def test_provider_rejects_missing_key():
    with pytest.raises(ProviderError):
        FootballDataClient("")


def test_provider_reports_rate_limit_without_leaking_key():
    client = FootballDataClient("do-not-print", session=Session({}, status=429))
    with pytest.raises(ProviderError) as exc:
        client.get_standings("PL")
    assert "429" in str(exc.value)
    assert "do-not-print" not in str(exc.value)


def test_sqlite_upsert_is_idempotent(tmp_path):
    store = SQLiteStore(tmp_path / "test.db")
    match = Match("fd:1", "PL", "fd:10", "fd:20", datetime(2026, 11, 24, tzinfo=timezone.utc), home_team_name="Arsenal", away_team_name="Chelsea")
    assert store.upsert_matches([match]) == 1
    assert store.upsert_matches([match]) == 1
    assert store.count_matches("PL") == 1
    assert store.list_teams() == {"fd:10": "Arsenal", "fd:20": "Chelsea"}



def test_evidence_is_persisted_with_provenance(tmp_path):
    from ub200_intelligence.storage import SQLiteStore

    store = SQLiteStore(tmp_path / "evidence.db")
    now = datetime.now(timezone.utc)
    item = Evidence(
        evidence_id="article-1",
        subject_id="fd:1",
        evidence_type=EvidenceType.INJURY,
        status=EvidenceStatus.REPORTED,
        source_name="BBC Sport",
        source_url="https://example.test/story",
        published_at=now - timedelta(minutes=10),
        retrieved_at=now,
        confidence=0.5,
        details={"title": "Injury report"},
    )
    assert store.upsert_evidence([item]) == 1
    with store.connect() as con:
        row = con.execute("SELECT status, source_name, source_url FROM evidence").fetchone()
    assert row["status"] == "reported"
    assert row["source_name"] == "BBC Sport"
    assert row["source_url"] == "https://example.test/story"



def test_storage_loads_only_finished_history_before_target(tmp_path):
    store = SQLiteStore(tmp_path / "history.db")
    finished = Match(
        "fd:old", "PL", "fd:1", "fd:2",
        datetime(2026, 11, 20, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=1,
        home_team_name="Arsenal", away_team_name="Chelsea",
    )
    upcoming = Match(
        "fd:next", "PL", "fd:1", "fd:3",
        datetime(2026, 11, 25, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Liverpool",
    )
    store.upsert_matches([finished, upcoming])
    history = store.load_history("PL", before=datetime(2026, 11, 25, tzinfo=timezone.utc))
    assert len(history) == 1
    assert history[0].home_goals == 2
    assert store.next_fixture("PL", after=datetime(2026, 11, 23, tzinfo=timezone.utc)).match_id == "fd:next"
    assert store.league_goal_averages(history) == (2.0, 1.0)


def test_summary_counts_cover_every_operational_dataset(tmp_path):
    store = SQLiteStore(tmp_path / "status.db")
    counts = store.summary_counts()
    assert set(counts) == {
        "matches", "teams", "standings", "evidence", "news_articles",
        "market_snapshots", "market_probabilities", "model_predictions", "daily_selections",
        "advanced_stats", "team_stat_snapshots", "legacy_archive_records", "selection_settlements", "publication_log", "provider_payloads", "source_observations",
    }
    assert all(value == 0 for value in counts.values())



def test_daily_selection_date_is_normalized_to_local_kickoff(tmp_path):
    from ub200_intelligence.markets import MarketSelection

    store = SQLiteStore(tmp_path / "selection-date.db")
    fixture = Match(
        "fd:late", "PL", "fd:1", "fd:2",
        datetime(2026, 11, 27, 23, 30, tzinfo=timezone.utc),
        status="timed", home_team_name="Home", away_team_name="Away",
    )
    store.upsert_matches([fixture])
    selection = MarketSelection("BTTS", "Oui", 0.7, 1.43)
    store.upsert_daily_selections(
        "2026-11-27", fixture.match_id, "test-v1",
        datetime.now(timezone.utc).isoformat(), [selection],
    )
    assert store.normalize_daily_selection_dates("Africa/Porto-Novo") == 1
    with store.connect() as con:
        row = con.execute("SELECT selection_date FROM daily_selections").fetchone()
    assert row["selection_date"] == "2026-11-28"



def test_upcoming_fixture_window_returns_all_ordered_candidates(tmp_path):
    store = SQLiteStore(tmp_path / "upcoming.db")
    base = datetime(2026, 11, 25, tzinfo=timezone.utc)
    matches = [
        Match(f"fd:{i}", "PL", f"fd:h{i}", f"fd:a{i}",
              base + timedelta(days=i), status="timed",
              home_team_name=f"Home {i}", away_team_name=f"Away {i}")
        for i in range(1, 4)
    ]
    store.upsert_matches(matches)
    rows = store.upcoming_fixtures(
        "PL", after=base, limit=10
    )
    assert [row.match_id for row in rows] == ["fd:1", "fd:2", "fd:3"]
    assert store.upcoming_fixtures("PL", after=base, limit=2)[-1].match_id == "fd:2"



def test_publication_ledger_allows_one_post_per_channel_day(tmp_path):
    store = SQLiteStore(tmp_path / "publications.db")
    assert store.begin_publication("p1", "-1001", "2026-11-24", "hash-1") is True
    assert store.begin_publication("p2", "-1001", "2026-11-24", "hash-2") is False
    store.finish_publication("p1", status="sent", message_id="123")
    assert store.begin_publication("p3", "-1001", "2026-11-24", "hash-3") is False
    assert store.begin_publication("p4", "-1001", "2026-11-25", "hash-4") is True


def test_failed_publication_can_retry_same_content_but_unknown_cannot(tmp_path):
    store = SQLiteStore(tmp_path / "publication-retry.db")
    assert store.begin_publication("p1", "-1001", "2026-11-24", "hash-1") is True
    store.finish_publication("p1", status="failed", error="401")
    assert store.begin_publication("p1", "-1001", "2026-11-24", "hash-1") is True
    store.finish_publication("p1", status="unknown", error="timeout")
    assert store.begin_publication("p1", "-1001", "2026-11-24", "hash-1") is False



def test_recent_team_risk_evidence_filters_fresh_reported_injuries_and_suspensions(tmp_path):
    store = SQLiteStore(tmp_path / "rss-risk.db")
    now = datetime.now(timezone.utc)
    evidence = [
        Evidence(
            "injury-fresh", "team-a", EvidenceType.INJURY, EvidenceStatus.REPORTED,
            "BBC Sport", "https://example.com/injury", now - timedelta(days=2),
            now - timedelta(days=2), confidence=0.5, details={"title": "Player ruled out"},
        ),
        Evidence(
            "suspension-rumour", "team-a", EvidenceType.SUSPENSION, EvidenceStatus.RUMOUR,
            "Google News", "https://example.com/rumour", now - timedelta(days=1),
            now - timedelta(days=1), confidence=0.5,
        ),
        Evidence(
            "return", "team-a", EvidenceType.RETURN, EvidenceStatus.REPORTED,
            "Sky Sports", "https://example.com/return", now - timedelta(days=1),
            now - timedelta(days=1), confidence=0.5,
        ),
        Evidence(
            "injury-old", "team-a", EvidenceType.INJURY, EvidenceStatus.REPORTED,
            "ESPN", "https://example.com/old", now - timedelta(days=10),
            now - timedelta(days=10), confidence=0.5,
        ),
    ]
    store.upsert_evidence(evidence)
    result = store.recent_team_risk_evidence(
        ["team-a"], since=(now - timedelta(days=7)).isoformat()
    )
    assert [item["evidence_type"] for item in result["team-a"]] == ["injury"]
    assert result["team-a"][0]["details"]["title"] == "Player ruled out"



def test_latest_market_odds_returns_newest_fresh_bookmaker_quote(tmp_path):
    store = SQLiteStore(tmp_path / "odds-cache.db")
    now = datetime.now(timezone.utc)
    store.upsert_market_snapshots([
        {
            "match_id": "fd:1", "provider_event_id": "event-old",
            "captured_at": (now - timedelta(hours=30)).isoformat(),
            "market": "1X2", "selection": "1", "best_odds": 2.0,
            "average_odds": 1.9, "bookmaker_count": 2,
        },
        {
            "match_id": "fd:1", "provider_event_id": "event-new",
            "captured_at": (now - timedelta(hours=1)).isoformat(),
            "market": "1X2", "selection": "1", "best_odds": 2.2,
            "average_odds": 2.1, "bookmaker_count": 3,
        },
    ])
    result = store.latest_market_odds(
        ["fd:1"], since=(now - timedelta(hours=26)).isoformat()
    )
    assert result["fd:1"][("1X2", "1")] == 2.2
    assert store.latest_market_odds(
        ["fd:1"], since=now.isoformat()
    ) == {}



def test_load_team_history_uses_all_competitions_without_future_leakage(tmp_path):
    store = SQLiteStore(tmp_path / "team-history.db")
    base = datetime(2026, 11, 1, tzinfo=timezone.utc)
    store.upsert_matches([
        Match(
            "fd:league", "PL", "fd:arsenal", "fd:chelsea",
            base, status="finished", home_score=2, away_score=0,
            home_team_name="Arsenal", away_team_name="Chelsea",
        ),
        Match(
            "fd:cup", "CL", "fd:real", "fd:arsenal",
            base + timedelta(days=2), status="finished", home_score=1, away_score=1,
            home_team_name="Real Madrid", away_team_name="Arsenal",
        ),
        Match(
            "fd:future", "CL", "fd:arsenal", "fd:barcelona",
            base + timedelta(days=20), status="finished", home_score=3, away_score=1,
            home_team_name="Arsenal", away_team_name="Barcelona",
        ),
        Match(
            "fd:other", "BL1", "fd:bayern", "fd:dortmund",
            base + timedelta(days=1), status="finished", home_score=2, away_score=2,
            home_team_name="Bayern", away_team_name="Dortmund",
        ),
        Match(
            "fd:unfinished", "PL", "fd:arsenal", "fd:spurs",
            base + timedelta(days=3), status="timed",
            home_team_name="Arsenal", away_team_name="Spurs",
        ),
    ])
    rows = store.load_team_history(
        ["fd:arsenal"], before=base + timedelta(days=10)
    )
    assert [row.competition_id for row in rows] == ["PL", "CL"]
    assert [row.home_goals for row in rows] == [2, 1]



def test_latest_market_odds_compares_latest_quote_per_provider(tmp_path):
    store = SQLiteStore(tmp_path / "multi-provider-odds.db")
    now = datetime.now(timezone.utc)
    store.upsert_market_snapshots([
        {
            "match_id": "fd:multi", "provider_event_id": "the-odds-event",
            "captured_at": (now - timedelta(hours=2)).isoformat(),
            "market": "1X2", "selection": "1", "best_odds": 2.4,
            "average_odds": 2.2, "bookmaker_count": 3,
        },
        {
            "match_id": "fd:multi", "provider_event_id": "the-odds-event",
            "captured_at": (now - timedelta(hours=1)).isoformat(),
            "market": "1X2", "selection": "1", "best_odds": 2.2,
            "average_odds": 2.1, "bookmaker_count": 3,
        },
        {
            "match_id": "fd:multi", "provider_event_id": "apifootball:123",
            "captured_at": (now - timedelta(minutes=30)).isoformat(),
            "market": "1X2", "selection": "1", "best_odds": 2.35,
            "average_odds": 2.25, "bookmaker_count": 4,
        },
    ])
    result = store.latest_market_odds(
        ["fd:multi"], since=(now - timedelta(hours=26)).isoformat()
    )
    # Use the latest quote per provider, then choose the best current price.
    assert result["fd:multi"][("1X2", "1")] == 2.35


def test_load_advanced_history_normalizes_public_match_stats_and_pre_match_cutoff(tmp_path):
    from ub200_intelligence.storage import SQLiteStore

    store = SQLiteStore(tmp_path / "advanced-history.db")
    kickoff = datetime(2026, 12, 1, 20, tzinfo=timezone.utc)
    match = Match(
        "openmatchday:abc", "openmatchday:ENG_1_premier-league",
        "public-team:arsenal", "public-team:chelsea", kickoff,
        status="finished", home_score=2, away_score=1,
        home_team_name="Arsenal", away_team_name="Chelsea",
    )
    store.upsert_matches([match])
    store.upsert_advanced_stats([{
        "match_id": match.match_id,
        "provider": "openmatchday",
        "competition_id": match.competition_id,
        "kickoff": kickoff.isoformat(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "stats": {
            "home_xg": 1.7, "away_xg": 0.8, "home_shots": 15,
            "away_shots": 7, "home_target": 6, "away_target": 2,
            "home_corners": 8, "away_corners": 3, "home_yellow": 2,
        },
    }])
    history = store.load_advanced_history(
        match.competition_id, before=kickoff + timedelta(days=1)
    )
    assert len(history) == 1
    assert history[0].home_xg == 1.7
    assert history[0].away_shots_on_target == 2
    assert history[0].home_corners == 8
    assert history[0].home_yellow_cards == 2
    assert store.load_advanced_history(match.competition_id, before=kickoff) == []



def test_team_identity_aliases_are_persistent_and_cannot_be_silently_remapped(tmp_path):
    from datetime import datetime, timezone
    from ub200_intelligence.domain import Match
    from ub200_intelligence.storage import SQLiteStore

    store = SQLiteStore(tmp_path / "identity.sqlite")
    match = Match(
        "fd:fixture-1", "PL", "fd:1", "fd:2",
        datetime(2026, 1, 1, tzinfo=timezone.utc),
        home_team_name="Manchester United", away_team_name="Arsenal",
    )
    store.upsert_matches([match])
    assert store.upsert_team_identity_alias(
        "API-Football", "33", "fd:1", "Man United"
    )
    assert store.resolve_team_identity("api-football", "33") == "fd:1"
    assert not store.upsert_team_identity_alias(
        "api-football", "33", "fd:2", "Man United"
    )
    assert store.resolve_team_identity("api-football", "33") == "fd:1"


def test_team_identity_alias_requires_matching_canonical_name_and_is_stable(tmp_path):
    store = SQLiteStore(tmp_path / "team-alias.db")
    store.upsert_matches([
        Match(
            "fd:match", "PL", "fd:arsenal", "fd:chelsea",
            datetime(2026, 11, 24, tzinfo=timezone.utc),
            home_team_name="Arsenal FC", away_team_name="Chelsea FC",
        )
    ])
    assert store.upsert_team_identity_alias(
        "OpenLigaDB", "team-101", "fd:arsenal", "Arsenal"
    ) is True
    assert store.resolve_team_identity("openligadb", "team-101") == "fd:arsenal"
    assert store.upsert_team_identity_alias(
        "openligadb", "team-101", "fd:chelsea", "Chelsea"
    ) is False
    assert store.upsert_team_identity_alias(
        "openligadb", "team-102", "fd:arsenal", "Chelsea"
    ) is False


def test_team_identity_alias_rejects_same_provider_name_for_other_canonical_club(tmp_path):
    store = SQLiteStore(tmp_path / "team-alias-collision.db")
    store.upsert_matches([
        Match(
            "fd:one", "PL", "fd:one-team", "fd:two-team",
            datetime(2026, 11, 24, tzinfo=timezone.utc),
            home_team_name="Arsenal", away_team_name="Chelsea",
        ),
        Match(
            "fd:three", "PL", "fd:three-team", "fd:four-team",
            datetime(2026, 11, 25, tzinfo=timezone.utc),
            home_team_name="Arsenal FC", away_team_name="Tottenham",
        ),
    ])
    assert store.upsert_team_identity_alias(
        "provider-x", "external-1", "fd:one-team", "Arsenal FC"
    ) is True
    assert store.upsert_team_identity_alias(
        "provider-x", "external-2", "fd:three-team", "Arsenal"
    ) is False


def test_confirmed_injury_requires_verified_official_source_and_basis(tmp_path):
    store = SQLiteStore(tmp_path / "confirmed-injury.db")
    now = datetime.now(timezone.utc)
    unverified = Evidence(
        "injury-unverified", "fd:arsenal", EvidenceType.INJURY,
        EvidenceStatus.CONFIRMED, "BBC Sport", "https://example.test/story",
        now, now, details={"confirmation_state": "reported"},
    )
    with pytest.raises(ValueError, match="official_source_verified"):
        store.upsert_evidence([unverified])

    verified = Evidence(
        "injury-official", "fd:arsenal", EvidenceType.INJURY,
        EvidenceStatus.CONFIRMED, "Arsenal official",
        "https://www.arsenal.com/news/example", now, now,
        details={
            "official_source_verified": True,
            "confirmation_basis": "Official club statement explicitly confirms injury",
        },
    )
    assert store.upsert_evidence([verified]) == 1
    risks = store.recent_team_risk_evidence(
        ["fd:arsenal"], since=(now - timedelta(days=1)).isoformat()
    )
    assert risks["fd:arsenal"][0]["status"] == "confirmed"


def test_evidence_provenance_keeps_each_collection_observation(tmp_path):
    store = SQLiteStore(tmp_path / "evidence-observations.db")
    first = datetime(2026, 12, 25, 10, tzinfo=timezone.utc)
    second = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
    for retrieved in (first, second):
        item = Evidence(
            "injury-1", "fd:arsenal", EvidenceType.INJURY,
            EvidenceStatus.REPORTED, "BBC Sport",
            "https://example.test/arsenal-injury",
            first - timedelta(hours=1), retrieved,
            details={"confirmation_state": "reported_not_confirmed"},
        )
        store.upsert_evidence([item])
    observations = store.list_source_observations("evidence", "injury-1:fd:arsenal")
    assert len(observations) == 2
    assert observations[0]["source_name"] == "BBC Sport"
    assert observations[0]["source_url"] == "https://example.test/arsenal-injury"
    assert observations[0]["evidence_status"] == "reported"
    assert observations[0]["retrieved_at"] != observations[1]["retrieved_at"]


def test_provider_payload_and_match_collection_are_recorded_with_provenance(tmp_path):
    store = SQLiteStore(tmp_path / "source-observations.db")
    retrieved = datetime.now(timezone.utc).isoformat()
    store.upsert_provider_payload(
        "api-football", "injuries:PL:2026", {"data": [{"player": 7}]}, retrieved
    )
    store.upsert_matches([Match(
        "fd:77", "PL", "fd:arsenal", "fd:chelsea",
        datetime(2026, 12, 26, 18, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    payload_obs = store.list_source_observations(
        "provider_payload", "api-football:injuries:PL:2026"
    )
    match_obs = store.list_source_observations("match", "fd:77")
    assert payload_obs[0]["source_name"] == "api-football"
    assert payload_obs[0]["retrieved_at"] == retrieved
    assert match_obs[0]["source_name"] == "football-data.org"


def test_market_snapshots_keep_individual_bookmaker_prices_for_same_market(tmp_path):
    store = SQLiteStore(tmp_path / "bookmaker-quotes.db")
    captured = datetime.now(timezone.utc).isoformat()
    store.upsert_market_snapshots([{
        "match_id": "fd:quotes",
        "provider_event_id": "odds-event-1",
        "captured_at": captured,
        "market": "1X2",
        "selection": "1",
        "best_odds": 2.1,
        "average_odds": 2.0,
        "bookmaker_count": 2,
        "bookmaker_quotes": [
            {"bookmaker": "book-a", "odds": 2.1},
            {"bookmaker": "book-b", "odds": 1.9},
        ],
    }])
    with store.connect() as con:
        rows = con.execute(
            """SELECT bookmaker,odds FROM market_quote_snapshots
               WHERE match_id=? ORDER BY bookmaker""",
            ("fd:quotes",),
        ).fetchall()
    assert [(row["bookmaker"], row["odds"]) for row in rows] == [
        ("book-a", 2.1), ("book-b", 1.9),
    ]
