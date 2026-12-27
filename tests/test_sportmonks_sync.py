from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.free_sources import ProviderPayload
from ub200_intelligence.providers.sportmonks_sync import sync_sportmonks
from ub200_intelligence.storage import SQLiteStore


class FakeSportmonks:
    def __init__(self, now):
        self.now = now
        self.calls = []
        self.fixture_row = {
            "id": 700,
            "league_id": 8,
            "season_id": 2026,
            "starting_at": (now + timedelta(days=2)).isoformat(),
            "participants": [
                {"id": 11, "name": "Arsenal", "meta": {"location": "home"}},
                {"id": 22, "name": "Chelsea", "meta": {"location": "away"}},
            ],
            "sidelined": [{
                "id": 901, "participant_id": 11, "player_id": 100,
                "sideline_id": 501, "type_id": 3,
            }],
            "statistics": [],
        }
        self.fixture_detail = {
            **self.fixture_row,
            "sidelined": [{
                "id": 901, "fixture_id": 700, "participant_id": 11,
                "player_id": 100, "sideline_id": 501, "type_id": 3,
                "player": {"id": 100, "display_name": "Player A"},
                "type": {"id": 3, "name": "Knee Surgery"},
                "sideline": {
                    "id": 501, "category": "injury", "completed": False,
                    "start_date": (now - timedelta(days=2)).date().isoformat(),
                    "end_date": None,
                },
            }],
            "statistics": [{
                "id": 801, "fixture_id": 700, "participant_id": 11,
                "type_id": 34, "type": {"name": "Corners"},
                "location": "home", "data": {"value": 5},
            }],
        }
    def fixtures_between(self, start, end, *, league_ids, include):
        self.calls.append("fixtures_between")
        return ProviderPayload(
            "sportmonks", "fixtures/between",
            {"data": [self.fixture_row]}, self.now.isoformat(),
        )
    def fixture(self, fixture_id, *, include):
        self.calls.append(f"fixture:{fixture_id}")
        return ProviderPayload(
            "sportmonks", f"fixtures/{fixture_id}",
            {"data": self.fixture_detail}, self.now.isoformat(),
        )


def test_sportmonks_sync_persists_current_absences_and_match_statistics(tmp_path):
    now = datetime.now(timezone.utc)
    store = SQLiteStore(tmp_path / "sportmonks.db")
    store.upsert_matches([Match(
        "fd:700", "PL", "fd:arsenal", "fd:chelsea",
        now + timedelta(days=2), status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    client = FakeSportmonks(now)
    result = sync_sportmonks(store, client, now=now)
    assert result["fixtures_received"] == 1
    assert result["fixtures_matched"] == 1
    assert result["evidence_saved"] == 1
    assert result["advanced_stats_saved"] == 1
    assert result["details_fetched"] == 1
    risks = store.recent_team_risk_evidence(
        ["fd:arsenal"], since=(now - timedelta(days=7)).isoformat()
    )
    assert risks["fd:arsenal"][0]["details"]["player_name"] == "Player A"
    assert risks["fd:arsenal"][0]["status"] == "reported"
    assert risks["fd:arsenal"][0]["details"]["confirmation_state"] == "reported_not_officially_confirmed"
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM advanced_stats WHERE provider='sportmonks'").fetchone()[0] == 1


def test_sportmonks_sync_reuses_cached_fixture_and_absence_details(tmp_path):
    now = datetime.now(timezone.utc)
    store = SQLiteStore(tmp_path / "sportmonks-cache.db")
    store.upsert_matches([Match(
        "fd:700", "PL", "fd:arsenal", "fd:chelsea",
        now + timedelta(days=2), status="timed",
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    client = FakeSportmonks(now)
    first = sync_sportmonks(store, client, now=now)
    second = sync_sportmonks(store, client, now=now)
    assert first["details_fetched"] == 1
    assert second["details_fetched"] == 0
    assert second["cache_hit"] is True
    assert client.calls == ["fixtures_between", "fixture:700"]



def test_unknown_sportmonks_sidelined_type_is_not_mislabelled_as_injury():
    from ub200_intelligence.domain import EvidenceType
    from ub200_intelligence.providers.sportmonks_sync import _sidelined_evidence

    now = datetime.now(timezone.utc)
    rows = _sidelined_evidence(
        {
            "id": 701,
            "league_id": 8,
            "sidelined": [{
                "id": 902, "participant_id": 11, "player_id": 101,
                "sideline_id": 502, "type": {"name": "Other"},
                "player": {"display_name": "Player B"},
            }],
        },
        {11: "fd:arsenal"},
        retrieved_at=now.isoformat(),
    )
    assert len(rows) == 1
    assert rows[0].evidence_type == EvidenceType.TEAM_NEWS
