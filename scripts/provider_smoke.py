"""Live, read-only probes for the configured free-tier APIs.

The Odds API free tier currently does not include soccer odds: only its sports
catalogue is probed because that endpoint is quota-free. OpenAI is never called.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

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
                        participants = sample_fixture.get("participants") or []
                        if participants:
                            team_id = int(participants[0]["id"])
                            season_id = int(sample_fixture["season_id"])
                            team_payload = sportmonks.team(team_id, season_id=season_id)
                            team_data = (team_payload.data or {}).get("data") or {}
                            team_sidelined = team_data.get("sidelined") or []
                            team_statistics = team_data.get("statistics") or []
                            print(
                                f"SPORTMONKS TEAM — team_id={team_id} season_id={season_id} ; "
                                f"sidelined={len(team_sidelined)} ; statistics={len(team_statistics)} ; "
                                f"team_keys={sorted(team_data.keys())}"
                            )
                            if team_sidelined:
                                print(
                                    "SPORTMONKS TEAM SIDELINED — "
                                    f"keys={sorted(team_sidelined[0].keys())}; "
                                    f"player={(team_sidelined[0].get('player') or {}).get('display_name')}; "
                                    f"type={(team_sidelined[0].get('type') or {}).get('name')}"
                                )
                            if team_statistics:
                                stat = team_statistics[0]
                                print(
                                    "SPORTMONKS TEAM STAT — "
                                    f"keys={sorted(stat.keys())}; "
                                    f"details={len(stat.get('details') or [])}"
                                )
                except Exception as exc:
                    print(f"ÉCHEC — Sportmonks sidelined/statistics: {type(exc).__name__}: {exc}")
        else:
            print("INFO — Sportmonks league coverage probe skipped; enable UB200_EXTENDED_PROVIDER_DIAGNOSTICS for a one-time audit.")
    else:
        print("NON CONFIGURÉ — Sportmonks")

    if os.getenv("THE_ODDS_API_KEY", "").strip():
        configured += 1
        checks.append(run(
            "The Odds API sports catalogue (endpoint sans quota)",
            lambda: TheOddsAPIClient().sports(),
            lambda d: isinstance(d, list) and len(d) > 0,
        ))
        print("INFO — forfait gratuit The Odds API : ne pas supposer la disponibilité des cotes football.")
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
