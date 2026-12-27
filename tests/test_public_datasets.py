import json

from ub200_intelligence.providers.public_datasets import (
    OpenFootballJSONCollector, OpenMatchdayCSVCollector, PublicFileDownloader,
    persist_public_matches,
)


class FakeResponse:
    status_code = 200
    def __init__(self, text):
        self.content = text.encode("utf-8")
    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append(url)
        value = self.payloads.get(url)
        if value is None:
            class Missing(FakeResponse):
                status_code = 404
            return Missing("")
        return FakeResponse(value)


def test_openfootball_normalizes_results_and_upcoming():
    url = "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/en.1.json"
    payload = {"matches": [
        {"date": "2026-12-01", "time": "20:00", "team1": "Arsenal FC", "team2": "Chelsea FC",
         "score": {"ft": [2, 1]}},
        {"date": "2026-12-08", "team1": "Arsenal FC", "team2": "Liverpool FC"},
    ]}
    collector = OpenFootballJSONCollector(
        downloader=PublicFileDownloader(session=FakeSession({url: json.dumps(payload)}))
    )
    rows = collector.collect("2026-27", {"PL": "en.1.json"})
    assert len(rows) == 2
    assert rows[0].match.status == "finished"
    assert (rows[0].match.home_score, rows[0].match.away_score) == (2, 1)
    assert rows[1].match.status == "scheduled"
    assert rows[0].match.home_team_id == "public-team:arsenal-fc"


def test_openmatchday_csv_keeps_missing_values_null():
    base = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data/ENG_1_premier-league"
    results = (
        "date,time,home,away,ft_home,ft_away,home_shots,home_xg,goal_minutes,source\n"
        "2026-12-01,20:00,Arsenal,Chelsea,2,1,12,,12,espn\n"
    )
    fixtures = "date,time,home,away\n2026-12-08,20:00,Arsenal,Liverpool\n"
    session = FakeSession({
        f"{base}/results_2627.csv": results,
        f"{base}/fixtures_2627.csv": fixtures,
    })
    rows = OpenMatchdayCSVCollector(downloader=PublicFileDownloader(session=session)).collect_league(
        "ENG_1_premier-league"
    )
    finished = next(row for row in rows if row.match.status == "finished")
    assert finished.stats["home_shots"] == 12
    assert finished.stats["home_xg"] is None
    assert finished.stats["goal_minutes"] == "12"
    assert sum(row.match.status == "scheduled" for row in rows) == 1


def test_public_dataset_records_are_namespaced_and_persist_stats(tmp_path):
    from ub200_intelligence.storage import SQLiteStore

    base = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data/ENG_1_premier-league"
    results = "date,time,home,away,ft_home,ft_away,home_shots\n2026-12-01,20:00,Arsenal,Chelsea,2,1,12\n"
    session = FakeSession({
        f"{base}/results_2627.csv": results,
        f"{base}/fixtures_2627.csv": "date,time,home,away\n",
    })
    records = OpenMatchdayCSVCollector(
        downloader=PublicFileDownloader(session=session)
    ).collect_league("ENG_1_premier-league")
    store = SQLiteStore(tmp_path / "ub200.db")
    summary = persist_public_matches(store, records)
    assert summary == {"matches": 1, "advanced_stats": 1}
    assert store.count_matches("openmatchday:ENG_1_premier-league") == 1
    with store.connect() as con:
        row = con.execute("SELECT stats_json FROM advanced_stats").fetchone()
    assert json.loads(row["stats_json"])["home_shots"] == 12



def test_openfootball_world_parser_handles_african_seasons_and_rollover():
    from ub200_intelligence.providers.public_datasets import OpenFootballWorldTXTCollector

    path = "africa/benin/2025-26_bj1.txt"
    source = """= Benin | Ligue 1 2025/26

▪ Matchday 1
  Sat Nov 15 2025
    16:00 AS Cotonou              v Dragons FC               2-1 (1-0)
           Buffles FC              v Loto FC                  0-0
  Sat Jan 10
    16:00 Dragons FC              v AS Cotonou               1-2 (0-1)
"""
    rows = OpenFootballWorldTXTCollector().parse(path, source)
    assert len(rows) == 3
    assert rows[0].match.kickoff.year == 2025
    assert rows[2].match.kickoff.year == 2026
    assert rows[0].match.status == "finished"
    assert (rows[0].match.home_score, rows[0].match.away_score) == (2, 1)
    assert rows[1].match.status == "finished"
