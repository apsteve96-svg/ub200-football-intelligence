from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.odds_api import TheOddsAPIClient


class Response:
    status_code = 200
    def json(self):
        return [{
            "id": "event-1",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "commence_time": "2026-11-27T19:00:00Z",
            "bookmakers": [{
                "key": "book-a",
                "markets": [
                    {"key": "h2h", "outcomes": [
                        {"name": "Arsenal", "price": 2.0},
                        {"name": "Draw", "price": 3.2},
                        {"name": "Chelsea", "price": 4.0},
                    ]},
                    {"key": "totals", "outcomes": [
                        {"name": "Over", "point": 2.5, "price": 1.9},
                        {"name": "Under", "point": 2.5, "price": 1.9},
                    ]},
                    {"key": "btts", "outcomes": [
                        {"name": "Yes", "price": 1.8}, {"name": "No", "price": 2.0}
                    ]},
                ],
            }],
        }]


class Session:
    def __init__(self):
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response()


def test_odds_api_normalizes_real_quotes_without_claiming_fair_probability():
    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal", away_team_name="Chelsea",
    )
    session = Session()
    client = TheOddsAPIClient("not-logged", session=session)
    rows = client.get_snapshots("PL", [fixture], "2026-11-27T12:00:00+00:00")
    assert len(rows) == 7
    assert {row["market"] for row in rows} == {"1X2", "total_goals", "BTTS"}
    assert next(row for row in rows if row["selection"] == "1")["best_odds"] == 2.0
    assert all(row["fair_probability"] is None for row in rows)
    assert session.calls[0][1]["params"]["markets"] == "h2h,totals,btts"


def test_odds_api_ignores_non_matching_events():
    fixture = Match(
        "fd:1", "PL", "h", "a", datetime(2026, 11, 27, 19, tzinfo=timezone.utc),
        status="timed", home_team_name="Liverpool", away_team_name="Chelsea",
    )
    assert TheOddsAPIClient("not-logged", session=Session()).get_snapshots("PL", [fixture]) == []
