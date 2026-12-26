from datetime import date, datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.api_football import APIFootballError, APIFootballPayload
from ub200_intelligence.providers.api_football_sync import sync_competition
from ub200_intelligence.storage import SQLiteStore


class FakeClient:
    def __init__(self):
        self.calls = []
        self.allowed_season_min = None
        self.allowed_season_max = None
    def season_allowed(self, season):
        if self.allowed_season_min is None or self.allowed_season_max is None:
            return True
        return self.allowed_season_min <= season <= self.allowed_season_max
    def _payload(self, endpoint, data):
        self.calls.append(endpoint)
        return APIFootballPayload(endpoint, data, datetime.now(timezone.utc).isoformat(), "90")
    def league_info(self, competition):
        return self._payload("leagues", [{
            "seasons": [{
                "year": 2026, "current": True,
                "coverage": {"injuries": True, "standings": True},
            }]
        }])
    def fixtures(self, competition, *, season, date_from, date_to):
        return self._payload("fixtures", [{
            "fixture": {"id": 9901, "date": "2026-11-27T19:00:00+00:00"},
            "teams": {
                "home": {"id": 10, "name": "Arsenal"},
                "away": {"id": 20, "name": "Chelsea"},
            },
        }])
    def injuries(self, competition, *, season):
        return self._payload("injuries", [{
            "fixture": {"id": 9901},
            "team": {"id": 10, "name": "Arsenal"},
            "player": {"id": 501, "name": "Player A", "type": "Missing Fixture", "reason": "Knee injury"},
        }])
    def standings(self, competition, *, season):
        return self._payload("standings", [{
            "league": {"standings": [[{
                "rank": 1, "team": {"id": 10, "name": "Arsenal"},
                "all": {"played": 10, "win": 8, "draw": 1, "lose": 1},
                "goals": {"for": 20, "against": 5}, "points": 25,
            }]]}
        }])
    def team_statistics(self, competition, *, season, team_id):
        return self._payload("teams/statistics", [{
            "team": {"id": team_id},
            "statistics": {
                "fixtures": {"played": {"total": 10}},
                "goals": {
                    "for": {"average": {"home": "2.1", "away": "1.2"}},
                    "against": {"average": {"home": "0.7", "away": "1.5"}},
                },
                "corners": {"for": {"total": 50}},
                "cards": {"yellow": {"total": 20}},
            },
        }])


def test_sync_persists_injuries_standings_and_uses_team_stats(tmp_path):
    store = SQLiteStore(tmp_path / "sync.db")
    kickoff = datetime(2026, 11, 27, 19, tzinfo=timezone.utc)
    store.upsert_matches([Match(
        "fd:1", "PL", "fd:10", "fd:20", kickoff, status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    client = FakeClient()
    result = sync_competition(
        store, client, "PL", today=date(2026, 11, 24), date_to=date(2026, 12, 8)
    )
    assert result["season"] == 2026
    assert result["current_season_available"] is True
    assert result["injuries"] == 1
    with store.connect() as con:
        injury = con.execute(
            "SELECT status,details_json FROM evidence WHERE evidence_type='injury'"
        ).fetchone()
    import json
    assert injury["status"] == "reported"
    assert json.loads(injury["details_json"])["confirmation_state"] == "reported_not_officially_confirmed"
    assert result["standings_saved"] == 1
    assert result["team_stats_saved"] == 2
    assert result["external_team_stats"]["fd:10"]["home_goals_for"] == 2.1
    assert result["external_team_stats"]["fd:20"]["away_goals_against"] == 1.5
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM evidence WHERE evidence_type='injury'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM standings").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM team_stat_snapshots").fetchone()[0] == 2


def test_sync_uses_daily_cache_instead_of_repeating_provider_calls(tmp_path):
    store = SQLiteStore(tmp_path / "cache.db")
    store.upsert_matches([Match(
        "fd:1", "PL", "fd:10", "fd:20",
        datetime(2026, 11, 27, 19, tzinfo=timezone.utc), status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    client = FakeClient()
    args = dict(store=store, client=client, competition="PL",
                today=date(2026, 11, 24), date_to=date(2026, 12, 8))
    first = sync_competition(**args)
    call_count = len(client.calls)
    second = sync_competition(**args)
    assert len(client.calls) == call_count
    assert all(second["cache"].values())
    assert first["team_stats_saved"] == 2
    assert second["team_stats_saved"] == 0



def test_sync_keeps_standings_when_fixtures_endpoint_is_plan_restricted(tmp_path):
    store = SQLiteStore(tmp_path / "partial-sync.db")
    store.upsert_matches([Match(
        "fd:1", "PL", "fd:10", "fd:20",
        datetime(2026, 11, 27, 19, tzinfo=timezone.utc), status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])

    class FixturesRestricted(FakeClient):
        def fixtures(self, competition, *, season, date_from, date_to):
            raise APIFootballError("timezone=invalid")

    result = sync_competition(
        store, FixturesRestricted(), "PL",
        today=date(2026, 11, 24), date_to=date(2026, 12, 8),
    )
    assert result["standings_saved"] == 1
    assert result["fixtures"] == 0
    assert any(item.startswith("fixtures:") for item in result["provider_errors"])
    assert result["team_stats_saved"] == 0



def test_free_plan_season_restriction_skips_followup_provider_calls(tmp_path):
    store = SQLiteStore(tmp_path / "plan-restricted.db")
    class FreePlanClient(FakeClient):
        def fixtures(self, competition, *, season, date_from, date_to):
            self.calls.append("fixtures")
            self.allowed_season_min = 2022
            self.allowed_season_max = 2024
            raise APIFootballError(
                "plan=Free plans do not have access to this season, try from 2022 to 2024."
            )

    client = FreePlanClient()
    result = sync_competition(
        store, client, "PL",
        today=date(2026, 11, 24), date_to=date(2026, 12, 8),
    )
    assert result["current_season_available"] is False
    assert any("blocked by API-Football plan" in item for item in result["provider_errors"])
    assert client.calls == ["leagues", "fixtures"]



def test_free_plan_season_range_is_cached_and_skips_future_season_calls(tmp_path):
    store = SQLiteStore(tmp_path / "plan-range-cache.db")
    store.upsert_provider_payload(
        "api-football", "plan-season-range",
        {"min": 2022, "max": 2024},
        datetime.now(timezone.utc).isoformat(),
    )
    client = FakeClient()
    result = sync_competition(
        store, client, "PL",
        today=date(2026, 11, 24), date_to=date(2026, 12, 8),
    )
    assert result["current_season_available"] is False
    assert client.calls == []
