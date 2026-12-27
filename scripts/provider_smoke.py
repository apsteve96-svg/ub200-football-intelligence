"""Live, read-only probes for configured football data providers.

The Odds API catalogue is probed without credits. API-Football date feeds are
quota-managed by the scheduled production cycle, not duplicated by this smoke.
OpenAI is never called.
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
from ub200_intelligence.ai_provider_router import AIProviderRouter, AIProviderError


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

    ai = AIProviderRouter(timeout=20.0)
    prompt = "Réponds uniquement par OK."
    if os.getenv("GEMINI_API_KEY", "").strip():
        configured += 1
        checks.append(run(
            "Gemini generateContent",
            lambda: ai._gemini(prompt),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ — Gemini")

    if os.getenv("FREEAI_API", "").strip():
        configured += 1
        checks.append(run(
            "Free.ai free auto route",
            lambda: ai._free_ai(prompt),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ — Free.ai")

    openrouter_key = ai._env("OPEN_ROUTER_API", "OPENROUTER_API_KEY")
    if openrouter_key:
        configured += 1
        checks.append(run(
            "OpenRouter explicitly free model",
            lambda: ai._chat_completion(
                prompt, provider="OpenRouter", key=openrouter_key,
                model=ai._env("OPENROUTER_MODEL", default="meta-llama/llama-3.3-70b-instruct:free"),
                endpoint="https://openrouter.ai/api/v1/chat/completions",
                require_free_model=True,
            ),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ — OpenRouter")

    nvidia_key = ai._env("NVIDIA_API", "NVIDIA_API_KEY")
    if nvidia_key and ai._enabled("UB200_ENABLE_NVIDIA_AI", True):
        configured += 1
        checks.append(run(
            "NVIDIA NIM chat completion",
            lambda: ai._chat_completion(
                prompt, provider="NVIDIA NIM", key=nvidia_key,
                model=ai._env("NVIDIA_MODEL", default="meta/llama-3.3-70b-instruct"),
                endpoint="https://integrate.api.nvidia.com/v1/chat/completions",
            ),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ/DÉSACTIVÉ — NVIDIA NIM")

    grok_key = ai._env("GROK_API", "XAI_API_KEY")
    if grok_key and ai._enabled("UB200_ENABLE_XAI_AI", True):
        configured += 1
        checks.append(run(
            "Grok chat completion",
            lambda: ai._chat_completion(
                prompt, provider="xAI", key=grok_key,
                model=ai._env("XAI_MODEL", default="grok-3-mini"),
                endpoint="https://api.x.ai/v1/chat/completions",
            ),
            lambda d: isinstance(d, str) and bool(d.strip()),
        ))
    else:
        print("NON CONFIGURÉ/DÉSACTIVÉ — Grok")

    print("IGNORÉ — OpenAI : aucune clé fournie pour ce projet.")
    print("INFO — TELEGRAM_API_ID/HASH : identifiants MTProto ; le Bot API est vérifié séparément.")
    if not configured:
        print("AVERTISSEMENT — aucun fournisseur optionnel configuré à sonder.")
        return 0
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
