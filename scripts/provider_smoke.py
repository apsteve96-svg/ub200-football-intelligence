"""Live read-only probes for configured free-tier providers; never prints credentials."""
from __future__ import annotations

import os
import sys

from ub200_intelligence.providers.free_sources import (
    ExternalProviderError,
    FootballDataIOClient,
    SportmonksClient,
    TheOddsAPIClient,
)
from ub200_intelligence.ai_writer import AIProviderError, MatchTextGenerator


def run(name, callback):
    try:
        result = callback()
        data = result.data if hasattr(result, "data") else result
        if isinstance(data, dict) and data.get("errors"):
            raise RuntimeError("provider returned an API error payload")
        print(f"OK — {name}")
        return True
    except Exception as exc:
        print(f"ÉCHEC — {name}: {type(exc).__name__}: {exc}")
        return False


def main() -> int:
    checks = []
    if os.getenv("FOOTBALLDATA_IO_API", "").strip():
        checks.append(run("FootballData.io fixtures", lambda: FootballDataIOClient().fixtures_today(limit=5)))
    else:
        print("NON CONFIGURÉ — FootballData.io")
    if os.getenv("SPORTMONKS_API_KEY", "").strip():
        checks.append(run("Sportmonks fixtures (couverture du forfait)", lambda: SportmonksClient().fixtures(per_page=1)))
    else:
        print("NON CONFIGURÉ — Sportmonks")
    if os.getenv("THE_ODDS_API_KEY", "").strip():
        checks.append(run("The Odds API sports catalog (sans crédit de cotes)", lambda: TheOddsAPIClient().sports()))
    else:
        print("NON CONFIGURÉ — The Odds API")
    if os.getenv("GEMINI_API_KEY", "").strip():
        checks.append(run("Gemini generation (requête minimale)", lambda: MatchTextGenerator()._gemini(
            "Réponds uniquement par le mot OK."
        )))
    else:
        print("NON CONFIGURÉ — Gemini")
    # OpenAI is deliberately NOT probed: it is the paid fallback and a probe could incur cost.
    print("IGNORÉ — OpenAI (service payant, aucun appel de test facturable)")
    return 1 if checks and not all(checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
