from types import SimpleNamespace

import pytest

from ub200_intelligence.providers import public_collection


class FakeStore:
    def __init__(self):
        self.manifests = []

    def get_provider_payload(self, provider, endpoint, *, max_age_hours):
        return None

    def upsert_provider_payload(self, provider, endpoint, payload, retrieved_at):
        self.manifests.append((provider, endpoint, payload, retrieved_at))


def test_registry_blocks_noncommercial_or_unreviewed_datasets():
    policy = public_collection.SOURCE_POLICY
    assert policy["openfootball-json"]["enabled_in_production"] is True
    assert policy["openfootball-world"]["enabled_in_production"] is True
    assert policy["open-matchday"]["enabled_in_production"] is False
    assert policy["11footy-dataset"]["commercial_use"] == "not_allowed"
    assert policy["openplay"]["enabled_in_production"] is False
    assert policy["statsbomb-open-data"]["enabled_in_production"] is False


def test_source_failures_are_isolated_and_manifests_keep_license(monkeypatch):
    store = FakeStore()
    fake = SimpleNamespace(match=SimpleNamespace(match_id="openfootball:test"))

    class JsonCollector:
        def collect_with_coverage(self, season, competitions):
            if season == "2020-21":
                raise RuntimeError("upstream unavailable")
            return [fake], {"PL": {"status": "available", "received": 1}}

    class WorldCollector:
        def collect(self):
            return [fake], {"missing.txt": "404"}

    def persist(_store, rows):
        return {"matches": len(rows), "advanced_stats": 0}

    monkeypatch.setattr(public_collection, "OpenFootballJSONCollector", JsonCollector)
    monkeypatch.setattr(public_collection, "OpenFootballWorldTXTCollector", WorldCollector)
    monkeypatch.setattr(public_collection, "persist_public_matches", persist)
    monkeypatch.setattr(
        public_collection, "reconcile_openfootball_records",
        lambda _store, _rows, *, season: {"imported": 0, "canonical_rows_written": 0},
    )

    report = public_collection.collect_open_datasets(
        store, seasons=("2019-20", "2020-21", "2021-22")
    )
    assert report["totals"]["matches"] == 3
    assert any(
        row["source"] == "openfootball-json" and row["status"] == "failed"
        for row in report["sources"]
    )
    assert any(
        row["source"] == "openfootball-world" and row["status"] == "partial"
        for row in report["sources"]
    )
    assert any(
        provider == "openfootball-json" and payload["license"] == "CC0-1.0"
        for provider, _endpoint, payload, _at in store.manifests
    )
    research_sources = {
        row["source"] for row in report["sources"]
        if row["status"] == "research_lane_available_not_yet_imported"
    }
    assert research_sources == {
        "open-matchday", "openplay", "statsbomb-open-data", "11footy-dataset"
    }


def test_empty_season_list_is_rejected():
    with pytest.raises(ValueError):
        public_collection.collect_open_datasets(FakeStore(), seasons=())
