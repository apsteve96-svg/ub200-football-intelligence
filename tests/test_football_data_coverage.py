from ub200_intelligence.providers.football_data import (
    FREE_TIER_COMPETITIONS, FootballDataClient, free_tier_competition_codes,
)


class Response:
    status_code = 200
    headers = {}
    def __init__(self, payload):
        self.payload = payload
    def json(self):
        return self.payload


class Session:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(self.payload)


def test_competition_discovery_returns_only_account_visible_leagues_and_cups():
    session = Session({"competitions": [
        {"code": "PL", "type": "LEAGUE", "currentSeason": {"startDate": "2026-08-01"}},
        {"code": "CL", "type": "CUP", "currentSeason": {"startDate": "2026-09-01"}},
        {"code": None, "type": "LEAGUE"},
        {"code": "TEST", "type": "OTHER"},
    ]})
    client = FootballDataClient("token", session=session)
    rows = client.get_competitions()
    assert [row["code"] for row in rows] == ["PL", "CL"]
    assert session.calls[0][0].endswith("/competitions")
    assert session.calls[0][1]["headers"]["X-Auth-Token"] == "token"



def test_free_tier_competition_filter_keeps_all_twelve_and_excludes_paid_catalogue_codes():
    catalogue = [
        {"code": code, "name": code}
        for code in (*FREE_TIER_COMPETITIONS, "CLI", "SA2", "PL2")
    ]
    assert free_tier_competition_codes(catalogue) == FREE_TIER_COMPETITIONS
    assert len(FREE_TIER_COMPETITIONS) == 12


def test_free_tier_competition_filter_reports_only_account_visible_codes():
    catalogue = [{"code": "PL"}, {"code": "BL1"}, {"code": "CLI"}]
    assert free_tier_competition_codes(catalogue) == ("PL", "BL1")
