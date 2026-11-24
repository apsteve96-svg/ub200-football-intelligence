from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.api_football import APIFootballPayload
from ub200_intelligence.providers.api_football_daily import sync_api_football_matchday
from ub200_intelligence.storage import SQLiteStore


class FakeAPIFootball:
    def __init__(self, now):
        self.now = now
        self.calls = []
        self.fixture = {
            "fixture": {"id": 456, "date": (now + timedelta(days=1)).isoformat()},
            "teams": {
                "home": {"id": 11, "name": "Arsenal"},
                "away": {"id": 22, "name": "Chelsea"},
            },
        }
        self.odds_event = {
            "fixture": {"id": 456, "date": (now + timedelta(days=1)).isoformat()},
            "bookmakers": [
                {
                    "id": 1, "name": "Bookmaker A",
                    "bets": [
                        {"name": "Match Winner", "values": [
                            {"value": "Home", "odd": "2.10"},
                            {"value": "Draw", "odd": "3.30"},
                            {"value": "Away", "odd": "3.60"},
                        ]},
                        {"name": "Goals Over/Under", "values": [
                            {"value": "Over 2.5", "odd": "1.85"},
                            {"value": "Under 2.5", "odd": "2.00"},
                        ]},
                        {"name": "Both Teams Score", "values": [
                            {"value": "Yes", "odd": "1.75"},
                            {"value": "No", "odd": "2.05"},
                        ]},
                        {"name": "Double Chance", "values": [
                            {"value": "Home/Draw", "odd": "1.30"},
                            {"value": "Draw/Away", "odd": "1.70"},
                            {"value": "Home/Away", "odd": "1.35"},
                        ]},
                    ],
                },
                {
                    "id": 2, "name": "Bookmaker B",
                    "bets": [
                        {"name": "Match Winner", "values": [
                            {"value": "Home", "odd": "2.20"},
                            {"value": "Draw", "odd": "3.20"},
                            {"value": "Away", "odd": "3.50"},
                        ]},
                    ],
                },
            ],
        }
        self.injury = {
            "fixture": {"id": 456},
            "player": {
                "id": 99, "name": "Player A", "type": "Questionable",
                "reason": "Knee injury",
            },
            "team": {"id": 11, "name": "Arsenal"},
            "league": {"id": 39, "name": "Premier League"},
        }

    def fixtures_by_date(self, match_date):
        self.calls.append("fixtures")
        return APIFootballPayload(
            "fixtures", [self.fixture], self.now.isoformat(), "80",
        )

    def odds_by_date(self, match_date, *, page=1):
        self.calls.append(f"odds:{page}")
        if page == 1:
            return APIFootballPayload(
                "odds", [self.odds_event], self.now.isoformat(), "79",
                {"current": 1, "total": 2},
            )
        return APIFootballPayload(
            "odds", [], (self.now + timedelta(seconds=1)).isoformat(), "78",
            {"current": 2, "total": 2},
        )

    def injuries_by_date(self, match_date):
        self.calls.append("injuries")
        return APIFootballPayload(
            "injuries", [self.injury], self.now.isoformat(), "77",
        )


def _store_with_match(tmp_path, now):
    store = SQLiteStore(tmp_path / "api-football-daily.db")
    store.upsert_matches([Match(
        "fd:456", "PL", "fd:arsenal", "fd:chelsea",
        now + timedelta(days=1), status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    return store


def test_api_football_daily_sync_maps_all_odds_markets_and_injuries(tmp_path):
    now = datetime.now(timezone.utc)
    store = _store_with_match(tmp_path, now)
    client = FakeAPIFootball(now)
    result = sync_api_football_matchday(store, client, ["PL"], now=now)

    assert result["fixtures_api"] == 1
    assert result["fixtures_local_window"] == 1
    assert result["fixtures_api_matched"] == 1
    assert result["odds_events"] == 1
    assert result["odds_pages"] == 2
    assert result["odds_events_with_fixture_info"] == 1
    assert result["odds_matches_local"] == 1
    assert result["odds_saved"] == 10
    assert result["injury_reports_matched"] == 1
    assert result["injury_saved"] == 1
    assert result["requests_remaining"] == "77"

    prices = store.latest_market_odds(
        ["fd:456"], since=(now - timedelta(hours=26)).isoformat()
    )["fd:456"]
    assert prices[("1X2", "1")] == 2.20
    assert prices[("1X2", "N")] == 3.30
    assert prices[("total_goals", "Over 2.5")] == 1.85
    assert prices[("BTTS", "Oui")] == 1.75
    assert prices[("double_chance", "1X")] == 1.30

    evidence = store.recent_team_risk_evidence(
        ["fd:arsenal"], since=(now - timedelta(days=1)).isoformat()
    )
    assert evidence["fd:arsenal"][0]["details"]["player_name"] == "Player A"
    assert evidence["fd:arsenal"][0]["details"]["competition"] == "PL"
    assert evidence["fd:arsenal"][0]["confidence"] == 0.6


def test_api_football_daily_sync_caches_all_pages_and_injuries(tmp_path):
    now = datetime.now(timezone.utc)
    store = _store_with_match(tmp_path, now)
    client = FakeAPIFootball(now)

    first = sync_api_football_matchday(store, client, ["PL"], now=now)
    second = sync_api_football_matchday(store, client, ["PL"], now=now)

    assert first["odds_cached"] is False
    assert second["odds_cached"] is True
    assert second["fixtures_cached"] is True
    assert second["injury_cached"] is True
    assert second["odds_saved"] == 10
    assert client.calls == ["fixtures", "odds:1", "odds:2", "injuries"]



def test_api_football_team_aliases_match_local_club_names(tmp_path):
    from ub200_intelligence.providers.api_football_daily import (
        _match_for_odds_event, _match_lookup,
    )
    from ub200_intelligence.providers.api_football_sync import _norm

    now = datetime.now(timezone.utc)
    match = Match(
        "fd:inter-leverkusen", "CL", "inter", "leverkusen",
        now + timedelta(hours=2), status="timed",
        home_team_name="FC Internazionale Milano",
        away_team_name="Bayer 04 Leverkusen",
    )
    matched = _match_for_odds_event(
        {
            "fixture": {"date": (now + timedelta(hours=2)).isoformat()},
            "teams": {
                "home": {"name": "Inter Milan"},
                "away": {"name": "Bayer Leverkusen"},
            },
        },
        _match_lookup([match]),
    )
    assert matched.match_id == "fd:inter-leverkusen"
    assert _norm("Bayern Munich") == _norm("FC Bayern München")



def test_suspended_api_football_errors_are_cached_and_not_retried_every_cycle(tmp_path):
    from ub200_intelligence.providers.api_football import APIFootballError

    class SuspendedClient:
        def __init__(self):
            self.calls = []
        def fixtures_by_date(self, match_date):
            self.calls.append("fixtures")
            raise APIFootballError("Your account is suspended")
        def odds_by_date(self, match_date, *, page=1):
            self.calls.append(f"odds:{page}")
            raise APIFootballError("Your account is suspended")
        def injuries_by_date(self, match_date):
            self.calls.append("injuries")
            raise APIFootballError("Your account is suspended")

    now = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)
    store = SQLiteStore(tmp_path / "suspended-api.db")
    client = SuspendedClient()
    first = sync_api_football_matchday(store, client, ["PL"], now=now)
    second = sync_api_football_matchday(
        store, client, ["PL"], now=now + timedelta(hours=6)
    )
    assert first["fixtures_error"] == "Your account is suspended"
    assert first["odds_error"] == "Your account is suspended"
    assert first["injury_error"] == "Your account is suspended"
    assert second["fixtures_cached"] is True
    assert second["odds_cached"] is True
    assert second["injury_cached"] is True
    assert client.calls == ["fixtures", "odds:1", "injuries"]
