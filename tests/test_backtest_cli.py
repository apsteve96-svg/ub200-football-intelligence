from runpy import run_path
from unittest.mock import patch


def test_backtest_reports_no_roi_without_archived_odds(tmp_path, capsys):
    main = run_path("scripts/backtest.py")["main"]
    database = tmp_path / "missing.db"
    with patch.dict("os.environ", {"UB200_DB_PATH": str(database)}):
        assert main() == 2
    assert "BASE ABSENTE" in capsys.readouterr().out
