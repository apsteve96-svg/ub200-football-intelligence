import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from production_cycle import database_label, publication_is_disabled  # noqa: E402


def test_publication_is_enabled_by_default(monkeypatch):
    monkeypatch.delenv("UB200_DISABLE_PUBLICATION", raising=False)
    assert publication_is_disabled() is False


def test_publication_dry_run_accepts_common_truthy_values(monkeypatch):
    for value in ("1", "true", "yes", "on", " TRUE "):
        monkeypatch.setenv("UB200_DISABLE_PUBLICATION", value)
        assert publication_is_disabled() is True


def test_publication_can_be_explicitly_reenabled(monkeypatch):
    for value in ("0", "false", "no", "off", ""):
        monkeypatch.setenv("UB200_DISABLE_PUBLICATION", value)
        assert publication_is_disabled() is False


def test_failed_telegram_publication_is_not_replayed_to_another_network(
    monkeypatch, tmp_path
):
    import json
    from types import SimpleNamespace
    import production_cycle

    monkeypatch.delenv("UB200_DISABLE_PUBLICATION", raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "ub200.json").write_text(
        json.dumps({
            "publishing": {"enabled": True, "max_posts_per_day": 1},
            "telegram": {"channel_id": "@ub200_test"},
        }),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    class Store:
        def __init__(self):
            self.finished = None

        def begin_publication(self, *args):
            return True

        def finish_publication(self, *args, **kwargs):
            self.finished = kwargs

    store = Store()

    class Publisher:
        def publish(self, channel_id, message):
            return SimpleNamespace(status="failed", error="Telegram unavailable")

    monkeypatch.setattr(production_cycle, "TelegramPublisher", Publisher)
    selection = SimpleNamespace(
        expected_value=0.05,
        probability=0.65,
        market="BTTS",
        selection="Oui",
        fair_odds=1.54,
        offered_odds=1.70,
    )

    production_cycle.publish_daily_selection(
        store, "2026-12-26", [("match-1", selection)], {"match-1": "Home - Away"}
    )

    assert store.finished == {
        "status": "failed",
        "message_id": None,
        "error": "Telegram unavailable",
    }


def test_database_label_never_exposes_postgres_connection_string(monkeypatch):
    monkeypatch.setenv("UB200_DATABASE_URL", "postgresql://user:secret@example.invalid/db")
    monkeypatch.setenv("UB200_DB_PATH", "/tmp/local.db")
    assert database_label() == "PostgreSQL (connexion configurée)"


def test_database_label_uses_local_path_when_postgres_is_not_configured(monkeypatch):
    monkeypatch.delenv("UB200_DATABASE_URL", raising=False)
    monkeypatch.setenv("UB200_DB_PATH", "/tmp/ub200.db")
    assert database_label() == "/tmp/ub200.db"


def test_catalogue_failure_does_not_disable_available_match_data():
    from production_cycle import can_analyze_available_fixtures

    # A failed catalogue lookup does not veto valid fixtures from another source/cache.
    assert can_analyze_available_fixtures(1) is True
    assert can_analyze_available_fixtures(0) is False


def test_catalogue_failure_does_not_mark_successful_fixture_collection_incomplete():
    from production_cycle import is_fixture_collection_complete

    assert is_fixture_collection_complete([], 2, 2) is True
    assert is_fixture_collection_complete(["BL1"], 1, 2) is False
    assert is_fixture_collection_complete([], 1, 2) is False
