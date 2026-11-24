"""Live, read-only probes for configured football data providers.

The Odds API catalogue is probed without credits; actual odds are quota-capped in
production. API-Football date-wide pre-match odds are probed once per smoke run.
OpenAI is never called.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

from ub200_intelligence.providers.api_football import APIFootballClient
from ub200_intelligence.providers.free_sources import (
    FootballDataIOClient,
    SportmonksClient,
    TheOddsAPIClient,
)
from ub200_intelligence.ai_writer import MatchTextGenerator


def run(name, callback, validate=lambda _value: True):
    try:
        result = callback()
        data = result.data if hasattr(result, "data") else result
        if not validate(data):
            raise RuntimeError("réponse vide ou structure inattendue")
        print(f"OK — {name}")
        return True
    except Exception as exc:
        # Provider exceptions are sanitized by the adapters; no URL or key is printed.
        print(f"ÉCHEC — {name}: {type(exc).__name__}: {exc}")
        return False


def main() -> int:
    checks: list[bool] = []
    configured = 0
    if os.getenv("FOOTBALLDATA_IO_API", "").strip():
        configured += 1
        checks.append(run(
            "FootballData.io fixtures/today",
            lambda: FootballDataIOClient().fixtures_today(limit=5),
            lambda d: isinstance(d, (dict, list)),
        ))
    else:
        print("NON CONFIGURÉ — FootballData.io")

    if os.getenv("SPORTMONKS_API_KEY", "").strip():
        configured += 1
        checks.append(run(
            "Sportmonks v3 fixtures (couverture du compte)",
            lambda: SportmonksClient().fixtures(per_page=1),
            lambda d: isinstance(d, dict) and not d.get("errors"),
        ))
        if os.getenv("UB200_EXTENDED_PROVIDER_DIAGNOSTICS", "false").strip().lower() in {"1", "true", "yes"}:
            sportmonks = SportmonksClient()
            covered_league_ids = []
            for league_name in ("Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1"):
                try:
                    result = sportmonks.league_search(league_name)
                    rows = (result.data or {}).get("data") or []
                    matching = [
                        row for row in rows
                        if league_name.casefold() in str(row.get("name") or "").casefold()
                    ]
                    if matching:
                        league = matching[0]
                        covered_league_ids.append(int(league["id"]))
                        season = league.get("currentSeason") or {}
                        print(
                            f"OK — Sportmonks couverture {league_name}: "
                            f"league_id={league.get('id')} season_id={season.get('id')}"
                        )
                    else:
                        print(f"NON COUVERT — Sportmonks {league_name}: aucun résultat dans le forfait")
                except Exception as exc:
                    print(f"ÉCHEC — Sportmonks {league_name}: {type(exc).__name__}: {exc}")
            if covered_league_ids:
                today = date.today()
                try:
                    enriched = sportmonks.fixtures_between(
                        (today - timedelta(days=7)).isoformat(),
                        (today + timedelta(days=14)).isoformat(),
                        league_ids=covered_league_ids,
                    )
                    fixtures = (enriched.data or {}).get("data") or []
                    sidelined = sum(len(item.get("sidelined") or []) for item in fixtures)
                    statistics = sum(len(item.get("statistics") or []) for item in fixtures)
                    if fixtures:
                        sample = fixtures[0]
                        participants = [
                            {"id": item.get("id"), "name": item.get("name"), "keys": sorted(item.keys()), "meta": item.get("meta")}
                            for item in (sample.get("participants") or [])
                        ]
                        sidelined_sample = next(
                            (item for fixture in fixtures for item in (fixture.get("sidelined") or [])),
                            {},
                        )
                        statistics_sample = next(
                            (item for fixture in fixtures for item in (fixture.get("statistics") or [])),
                            {},
                        )
                        print(
                            "SPORTMONKS STRUCTURE — "
                            f"fixture_keys={sorted(sample.keys())}; "
                            f"participants={participants}; "
                            f"sidelined_keys={sorted(sidelined_sample.keys())}; "
                            f"sidelined_player={(sidelined_sample.get('player') or {}).get('display_name') or (sidelined_sample.get('player') or {}).get('name')}; "
                            f"sidelined_type={(sidelined_sample.get('type') or {}).get('name')}; "
                            f"statistics_keys={sorted(statistics_sample.keys())}; "
                            f"statistics_type={(statistics_sample.get('type') or {}).get('name')}"
                        )
                    print(
                        f"SPORTMONKS ENRICHISSEMENT — fixtures={len(fixtures)} ; "
                        f"indisponibilités={sidelined} ; blocs_statistiques={statistics}"
                    )
                    if fixtures:
                        sample_fixture = fixtures[0]
                        detail = sportmonks.fixture(
                            int(sample_fixture["id"]),
                            include="participants;sidelined.player;sidelined.type;sidelined.sideline;statistics.type",
                        )
                        detail_data = (detail.data or {}).get("data") or {}
                        detailed_sidelined = detail_data.get("sidelined") or []
                        detailed_statistics = detail_data.get("statistics") or []
                        print(
                            f"SPORTMONKS FIXTURE DETAIL — id={sample_fixture['id']} ; "
                            f"sidelined={len(detailed_sidelined)} ; "
                            f"statistics={len(detailed_statistics)}"
                        )
                        if detailed_sidelined:
                            absence = detailed_sidelined[0]
                            player = absence.get("player") or {}
                            absence_type = absence.get("type") or {}
                            sideline = absence.get("sideline") or {}
                            print(
                                "SPORTMONKS SIDELINED DETAIL — "
                                f"keys={sorted(absence.keys())}; "
                                f"player={player.get('display_name') or player.get('name')}; "
                                f"type={absence_type.get('name')}; "
                                f"category={sideline.get('category') or absence.get('category')}; "
                                f"completed={sideline.get('completed', absence.get('completed'))}"
                            )
                        if detailed_statistics:
                            stat = detailed_statistics[0]
                            print(
                                "SPORTMONKS STATISTIC DETAIL — "
                                f"keys={sorted(stat.keys())}; "
                                f"type={(stat.get('type') or {}).get('name')}; "
                                f"value={(stat.get('data') or {}).get('value')}"
                            )
                except Exception as exc:
                    print(f"ÉCHEC — Sportmonks sidelined/statistics: {type(exc).__name__}: {exc}")
        else:
            print("INFO — Sportmonks league coverage probe skipped; enable UB200_EXTENDED_PROVIDER_DIAGNOSTICS for a one-time audit.")
    else:
        print("NON CONFIGURÉ — Sportmonks")

    if os.getenv("API_FOOTBALL_KEY", "").strip():
        configured += 1
        probe_date = date.today() + timedelta(days=1)
        api_football = APIFootballClient()
        def probe_api_football_odds():
            payload = api_football.odds_by_date(probe_date, page=1)
            print(
                f"API-FOOTBALL COTES — date={probe_date.isoformat()} ; "
                f"matchs={len(payload.data)} ; pages={(payload.paging or {}).get('total', 1)} ; "
                f"requêtes restantes={payload.requests_remaining}"
            )
            return payload
        def probe_api_football_injuries():
            payload = api_football.injuries_by_date(probe_date)
            print(
                f"API-FOOTBALL INDISPONIBILITÉS — date={probe_date.isoformat()} ; "
                f"joueurs={len(payload.data)} ; requêtes restantes={payload.requests_remaining}"
            )
            return payload
        def probe_api_football_fixtures():
            payload = api_football.fixtures_by_date(probe_date)
            print(
                f"API-FOOTBALL FIXTURES — date={probe_date.isoformat()} ; "
                f"matchs={len(payload.data)} ; requêtes restantes={payload.requests_remaining}"
            )
            return payload
        def probe_api_football_yesterday_stats():
            yesterday = date.today() - timedelta(days=1)
            fixtures_payload = api_football.fixtures_by_date(yesterday)
            finished = [
                item for item in fixtures_payload.data
                if str(((item.get("fixture") or {}).get("status") or {}).get("short") or "")
                in {"FT", "AET", "PEN"}
            ]
            if not finished:
                print(
                    f"API-FOOTBALL STATISTIQUES — date={yesterday.isoformat()} ; "
                    "aucun match terminé disponible pour le test"
                )
                return []
            fixture_id = int(finished[0]["fixture"]["id"])
            stats_payload = api_football.fixture_statistics(fixture_id)
            stat_count = sum(len(item.get("statistics") or []) for item in stats_payload.data)
            print(
                f"API-FOOTBALL STATISTIQUES — fixture={fixture_id} ; "
                f"équipes={len(stats_payload.data)} ; indicateurs={stat_count} ; "
                f"requêtes restantes={stats_payload.requests_remaining}"
            )
            return stats_payload
        checks.append(run(
            "API-Football pre-match odds for tomorrow",
            probe_api_football_odds,
            lambda d: isinstance(d, list),
        ))
        checks.append(run(
            "API-Football injuries for tomorrow",
            probe_api_football_injuries,
            lambda d: isinstance(d, list),
        ))
        checks.append(run(
            "API-Football fixtures for tomorrow",
            probe_api_football_fixtures,
            lambda d: isinstance(d, list),
        ))
        checks.append(run(
            "API-Football completed-match statistics",
            probe_api_football_yesterday_stats,
            lambda d: isinstance(d, list),
        ))
    else:
        print("NON CONFIGURÉ — API-Football")

    if os.getenv("THE_ODDS_API_KEY", "").strip():
        configured += 1
        def probe_odds_sports():
            payload = TheOddsAPIClient().sports()
            soccer = [
                f"{item.get('key')} ({item.get('title')})"
                for item in payload.data
                if str(item.get("key") or "").startswith("soccer_")
                and item.get("active", True)
            ]
            print(f"THE ODDS API SOCCER CATALOGUE — {len(soccer)} sports actifs : {', '.join(soccer)}")
            return payload
        checks.append(run(
            "The Odds API sports catalogue (endpoint sans quota)",
            probe_odds_sports,
            lambda d: isinstance(d, list) and len(d) > 0,
        ))
        print("INFO — collecte réelle des cotes limitée par marché, calendrier et quota mensuel.")
    else:
        print("NON CONFIGURÉ — The Odds API")

    if os.getenv("GEMINI_API_KEY", "").strip():
        configured += 1
        checks.append(run(
            "Gemini 3.5 Flash-Lite generateContent",
            lambda: MatchTextGenerator()._gemini("Réponds uniquement par le mot OK."),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ — Gemini")

    print("IGNORÉ — OpenAI : API payante, aucun appel de test ne sera facturé.")
    print("INFO — TELEGRAM_API_ID/HASH : identifiants MTProto ; le Bot API est vérifié séparément.")
    if not configured:
        print("AVERTISSEMENT — aucun fournisseur optionnel configuré à sonder.")
        return 0
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
