from pathlib import Path
from unittest.mock import patch

import scripts.backtest as backtest


def test_backtest_reports_no_roi_without_archived_odds(tmp_path, capsys):
    database = tmp_path / "missing.db"
    with patch.dict("os.environ", {"UB200_DB_PATH": str(database)}):
        assert backtest.main() == 2
    assert "BASE ABSENTE" in capsys.readouterr().out
