from ub200_intelligence.cli import main


def test_status_does_not_create_missing_database(tmp_path, capsys):
    database = tmp_path / "missing.db"
    assert main(["status", "--db", str(database)]) == 2
    assert not database.exists()
    assert "Base absente" in capsys.readouterr().out
