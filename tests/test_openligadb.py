from datetime import datetime, timezone

from ub200_intelligence.providers.openligadb import (
    OpenLigaDBClient, _final_score, collect_openligadb,
)


def test_openligadb_parser_extracts_only_full_time_score():
    row = {
        "matchIsFinished": True,
        "matchResults": [
            {"resultTypeID": 1, "pointsTeam1": 1, "pointsTeam2": 0},
            {"resultTypeID": 2, "pointsTeam1": 2, "pointsTeam2": 1},
        ],
    }
    assert _final_score(row) == (2, 1)


def test_openligadb_parser_does_not_guess_missing_final_score():
    assert _final_score({"matchIsFinished": True, "matchResults": []}) == (None, None)
    assert _final_score({"matchIsFinished": False, "matchResults": []}) == (None, None)


def test_openligadb_client_parses_array_response():
    class Response:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return [{"matchID": 42}]
    class Session:
        def get(self, *args, **kwargs): return Response()
    assert OpenLigaDBClient(session=Session()).get_matches("bl1", 2026) == [{"matchID": 42}]


class FakeStore:
    def __init__(self):
        self.matches = []
        self.payloads = {}
        self.aliases = []
    def list_teams(self):
        return {"fd:1": "Bayern München", "fd:2": "Borussia Dortmund"}
    def get_provider_payload(self, provider, key, *, max_age_hours):
        return self.payloads.get((provider, key))
    def upsert_provider_payload(self, provider, key, payload, retrieved_at):
        self.payloads[(provider, key)] = payload
    def upsert_team_identity_alias(self, provider, external_id, canonical_id, external_name):
        self.aliases.append((provider, external_id, canonical_id, external_name))
        return True
    def upsert_matches(self, matches):
        self.matches.extend(matches)
        return len(matches)


def test_openligadb_collection_uses_canonical_team_ids_and_namespaced_match_ids():
    store = FakeStore()
    class Client:
        def get_matches(self, league, season):
            return [{
                "matchID": 123, "leagueShortcut": "bl1",
                "matchDateTimeUTC": "2026-12-20T14:30:00Z",
                "matchIsFinished": True,
                "team1": {"teamInfoId": 40, "teamName": "FC Bayern München"},
                "team2": {"teamInfoId": 41, "teamName": "Borussia Dortmund"},
                "matchResults": [{"resultTypeID": 2, "pointsTeam1": 3, "pointsTeam2": 1}],
            }]
    result = collect_openligadb(store, client=Client(), leagues=("bl1",), season=2026)
    assert result["totals"]["received"] == 1
    assert store.matches[0].match_id == "openligadb:123"
    assert store.matches[0].home_team_id == "fd:1"
    assert store.matches[0].away_team_id == "fd:2"
    assert (store.matches[0].home_score, store.matches[0].away_score) == (3, 1)
    assert store.aliases[0][0] == "openligadb"


def test_openligadb_cache_prevents_repeated_api_calls():
    store = FakeStore()
    store.payloads[("openligadb", "matches:bl1:2026")] = {"status": "success", "received": 30}
    class Client:
        def get_matches(self, *_):
            raise AssertionError("cached league must not be requested")
    report = collect_openligadb(store, client=Client(), leagues=("bl1",), season=2026)
    assert report["sources"][0]["status"] == "unchanged"
