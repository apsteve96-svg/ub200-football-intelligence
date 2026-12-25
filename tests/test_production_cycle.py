import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from production_cycle import publication_is_disabled  # noqa: E402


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
