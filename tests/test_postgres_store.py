from ub200_intelligence.postgres_store import HybridRow, translate_sql


def test_translates_qmark_placeholders_without_touching_question_mark_literals():
    sql = "SELECT * FROM matches WHERE match_id=? AND status='?'"
    assert translate_sql(sql) == "SELECT * FROM matches WHERE match_id=%s AND status='?'"


def test_translates_sqlite_julianday_to_postgres_epoch_expression():
    sql = "SELECT 1 WHERE julianday(kickoff) < julianday(?)"
    translated = translate_sql(sql)
    assert "EXTRACT(EPOCH FROM (kickoff::timestamptz))" in translated
    assert "EXTRACT(EPOCH FROM (%s::timestamptz))" in translated
    assert "julianday" not in translated


def test_translates_insert_or_ignore_to_postgres_conflict_clause():
    sql = "INSERT OR IGNORE INTO source_observations (id) VALUES(?)"
    assert translate_sql(sql) == (
        "INSERT INTO source_observations (id) VALUES(%s) ON CONFLICT DO NOTHING"
    )


def test_hybrid_row_supports_named_positional_and_mapping_access():
    row = HybridRow(("match-1", "scheduled"), ("match_id", "status"))
    assert row[0] == "match-1"
    assert row["status"] == "scheduled"
    assert dict(row) == {"match_id": "match-1", "status": "scheduled"}
