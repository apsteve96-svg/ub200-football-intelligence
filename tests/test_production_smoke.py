import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import production_smoke


def test_production_smoke_skips_telegram_and_metricool_when_publication_disabled(monkeypatch):
    monkeypatch.setenv("UB200_DISABLE_PUBLICATION", "true")
    monkeypatch.setattr(production_smoke, "check_football_data", lambda: None)

    def forbidden():
        raise AssertionError("publication provider must not be checked while disabled")

    monkeypatch.setattr(production_smoke, "check_metricool", forbidden)
    monkeypatch.setattr(production_smoke, "check_telegram", forbidden)

    assert production_smoke.main() == 0
