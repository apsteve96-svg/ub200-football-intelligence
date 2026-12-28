from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.odds_api import TheOddsAPIClient


class Response:
    status_code = 200

    def __init__(self, markets="h2h,totals"):
        self.markets = set(markets.split(","))

    def json(self):
        return [{
            "id": "event-1",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "commence_time": "2026-11-27T19:00:00Z",
            "bookmakers": [{
                "key": "book-a",
                "markets": [market for market in [
                    {"key": "h2h", "outcomes": [
                        {"name": "Arsenal", "price": 2.0},
                        {"name": "Draw", "price": 3.2},
                        {"name": "Chelsea", "price": 4.0},
                    ]},
                    {"key": "totals", "outcomes": [
                        {"name": "Over", "point": 2.5, "price": 1.9},
                        {"name": "Under", "point": 2.5, "price": 1.9},
                    ]},
                    {"key": "spreads", "outcomes": [
                        {"name": "Arsenal", "point": -0.5, "price": 2.1},
                        {"name": "Chelsea", "point": 0.5, "price": 1.8},
                    ]},
                    {"key": "btts", "outcomes": [
                        {"name": "Yes", "price": 1.7},
                        {"name": "No", "price": 2.1},
                    ]},
                ] if market["key"] in self.markets],
            }],
        }]


class Session:
    def __init__(self):
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(kwargs.get("params", {}).get("markets", "h2h,totals"))


def test_odds_api_normalizes_real_quotes_without_claiming_fair_probability():
    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )
    session = Session()
    client = TheOddsAPIClient("not-logged", session=session)
    rows = client.get_snapshots("PL", [fixture], "2026-11-27T12:00:00+00:00")
    assert len(rows) == 5
    assert client.events_received == 1
    assert client.events_matched == 1
    assert client.snapshots_generated == 5
    assert {row["market"] for row in rows} == {"1X2", "total_goals"}
    assert next(row for row in rows if row["selection"] == "1")["best_odds"] == 2.0
    assert all(row["fair_probability"] is None for row in rows)
    assert session.calls[0][1]["params"]["markets"] == "h2h,totals"


def test_odds_api_btts_is_normalized_only_when_explicitly_requested():
    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )
    session = Session()
    rows = TheOddsAPIClient("not-logged", session=session).get_snapshots(
        "PL", [fixture], markets="btts",
    )
    assert len(rows) == 2
    assert {row["market"] for row in rows} == {"BTTS"}
    assert session.calls[0][1]["params"]["markets"] == "btts"


def test_odds_api_ignores_non_matching_events():
    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Liverpool", away_team_name="Chelsea",
    )
    assert TheOddsAPIClient("not-logged", session=Session()).get_snapshots("PL", [fixture]) == []



def test_odds_api_supports_all_free_tier_competition_keys_and_h2h_only():
    from ub200_intelligence.providers.odds_api import SPORT_KEYS

    assert {"PL", "PD", "SA", "BL1", "FL1", "ELC", "DED", "PPL", "BSA", "CL", "EC", "WC"} == set(SPORT_KEYS)
    fixture = Match(
        "fd:1", "DED", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Ajax", away_team_name="PSV",
    )
    session = Session()
    TheOddsAPIClient("not-logged", session=session).get_snapshots(
        "DED", [fixture], markets="h2h"
    )
    assert session.calls[0][1]["params"]["markets"] == "h2h"



def test_odds_api_matches_common_provider_club_aliases():
    class AliasResponse:
        status_code = 200
        def json(self):
            return [{
                "id": "alias-event",
                "home_team": "Bournemouth",
                "away_team": "Bayer Leverkusen",
                "commence_time": "2026-11-27T19:00:00Z",
                "bookmakers": [{
                    "key": "book-a",
                    "markets": [{
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Bournemouth", "price": 2.1},
                            {"name": "Draw", "price": 3.2},
                            {"name": "Bayer Leverkusen", "price": 3.4},
                        ],
                    }],
                }],
            }]
    class AliasSession:
        def get(self, url, **kwargs):
            return AliasResponse()

    fixture = Match(
        "fd:alias", "PL", "h", "a",
        datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed",
        home_team_name="AFC Bournemouth",
        away_team_name="Bayer 04 Leverkusen",
    )
    rows = TheOddsAPIClient("not-logged", session=AliasSession()).get_snapshots(
        "PL", [fixture]
    )
    assert len(rows) == 3
    assert {row["match_id"] for row in rows} == {"fd:alias"}


def test_odds_api_maps_home_and_away_team_totals():
    class TeamTotalsResponse:
        status_code = 200

        def json(self):
            return [{
                "id": "team-total-event",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "commence_time": "2026-11-27T19:00:00Z",
                "bookmakers": [{
                    "key": "book-a",
                    "markets": [{
                        "key": "team_totals",
                        "outcomes": [
                            {"name": "Over", "description": "Arsenal", "point": 1.5, "price": 2.0},
                            {"name": "Under", "description": "Arsenal", "point": 1.5, "price": 1.8},
                            {"name": "Over", "description": "Chelsea", "point": 0.5, "price": 1.9},
                            {"name": "Under", "description": "Chelsea", "point": 0.5, "price": 1.9},
                        ],
                    }],
                }],
            }]

    class TeamTotalsSession:
        def get(self, url, **kwargs):
            return TeamTotalsResponse()

    fixture = Match(
        "fd:team-totals", "PL", "h", "a",
        datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )
    rows = TheOddsAPIClient("not-logged", session=TeamTotalsSession()).get_snapshots(
        "PL", [fixture], markets="team_totals",
    )
    assert {row["market"] for row in rows} == {
        "home_team_goals", "away_team_goals",
    }
    assert {row["selection"] for row in rows} == {"Over 1.5", "Under 1.5", "Over 0.5", "Under 0.5"}



def test_event_odds_endpoint_collects_btts_and_tracks_quota_headers():
    class EventResponse:
        status_code = 200
        headers = {
            "x-requests-remaining": "34",
            "x-requests-used": "466",
            "x-requests-last": "1",
        }

        def json(self):
            return {
                "id": "event-1",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "commence_time": "2026-11-27T19:00:00Z",
                "bookmakers": [{
                    "key": "book-a",
                    "markets": [{
                        "key": "btts",
                        "outcomes": [
                            {"name": "Yes", "price": 1.7},
                            {"name": "No", "price": 2.1},
                        ],
                    }],
                }],
            }

    class EventSession:
        def __init__(self):
            self.calls = []

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return EventResponse()

    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )
    session = EventSession()
    client = TheOddsAPIClient("not-logged", session=session)
    rows = client.get_event_snapshots("PL", "event-1", fixture)

    assert len(rows) == 2
    assert {row["market"] for row in rows} == {"BTTS"}
    assert {row["selection"] for row in rows} == {"Oui", "Non"}
    assert "/sports/soccer_epl/events/event-1/odds" in session.calls[0][0]
    assert session.calls[0][1]["params"]["markets"] == "btts"
    assert client.quota_remaining == "34"
    assert client.quota_last_cost == "1"
