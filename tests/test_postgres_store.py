from ub200_intelligence.postgres_store import HybridRow, translate_sql


def test_translates_qmark_placeholders_without_touching_question_mark_literals():
    sql = "SELECT * FROM matches WHERE match_id=? AND status='?'"
    assert translate_sql(sql) == "SELECT * FROM matches WHERE match_id=%s AND status='?'"


def test_escapes_percent_signs_inside_sql_string_literals_for_psycopg():
    sql = "SELECT team_id FROM teams WHERE team_id LIKE 'fd:%' OR team_id LIKE 'public-team:%'"
    assert translate_sql(sql) == (
        "SELECT team_id FROM teams WHERE team_id LIKE 'fd:%%' OR team_id LIKE 'public-team:%%'"
    )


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


def test_postgres_connection_executemany_uses_cursor_api():
    from ub200_intelligence.postgres_store import PostgresConnection

    class Cursor:
        def __init__(self):
            self.statement = None
            self.parameters = None

        def executemany(self, statement, parameters):
            self.statement = statement
            self.parameters = list(parameters)

    class Connection:
        def __init__(self):
            self.created_cursor = Cursor()

        def cursor(self):
            return self.created_cursor

    raw = Connection()
    result = PostgresConnection(raw).executemany(
        "INSERT INTO teams (team_id) VALUES(?)",
        [("home",), ("away",)],
    )
    assert result is raw.created_cursor
    assert result.statement == "INSERT INTO teams (team_id) VALUES(%s)"
    assert result.parameters == [("home",), ("away",)]
