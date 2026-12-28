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

def test_odds_market_policy_preserves_free_quota_across_competitions(monkeypatch):
    from production_cycle import odds_markets_for_competition

    monkeypatch.setenv("UB200_ODDS_MARKETS", "auto")
    assert odds_markets_for_competition("PL") == "h2h,spreads,totals"
    assert odds_markets_for_competition("PD") == "h2h"
    assert odds_markets_for_competition("SA") == "h2h"
    assert odds_markets_for_competition("BL1") == "h2h"


def test_odds_market_policy_honors_explicit_repository_override(monkeypatch):
    from production_cycle import odds_markets_for_competition

    monkeypatch.setenv("UB200_ODDS_MARKETS", "h2h,totals")
    assert odds_markets_for_competition("BL1") == "h2h,totals"


def test_recent_risk_evidence_is_checked_before_any_prediction_is_persisted():
    source_path = Path(__file__).resolve().parents[1] / "scripts" / "production_cycle.py"
    source = source_path.read_text(encoding="utf-8")
    fixture_section_start = source.index("        for fixture in fixtures:")
    fixture_section_end = source.index("                offered = odds_by_match.get", fixture_section_start)
    fixture_section = source[fixture_section_start:fixture_section_end]

    risk_check = fixture_section.index("risk_evidence = store.recent_team_risk_evidence")
    risk_abstention = fixture_section.index("if risk_evidence:", risk_check)
    market_gate = fixture_section.index("if not market_rows:")
    prediction_write = fixture_section.index("store.upsert_model_prediction")
    market_write = fixture_section.index("store.upsert_market_probabilities")

    assert risk_check < risk_abstention < market_gate < prediction_write < market_write
    assert "aucune probabilité" in fixture_section
    assert "if any(item.market == \"1X2\" for item in market_rows):" in fixture_section
    assert fixture_section.index("if any(item.market == \"1X2\" for item in market_rows):") < prediction_write
