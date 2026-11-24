"""Optional football-data.io, Sportmonks and The Odds API adapters.

All clients are read-only, keep credentials out of logs/errors and return raw provider
payloads with explicit provenance. Coverage and quotas remain provider-plan dependent.
"""
from __future__ import annotations

import os
from urllib.parse import quote
from dataclasses import dataclass
from typing import Any

import requests


class ExternalProviderError(RuntimeError):
    """Sanitized provider error; never contains request URLs or credentials."""


@dataclass(frozen=True, slots=True)
class ProviderPayload:
    provider: str
    endpoint: str
    data: Any
    retrieved_at: str
    quota_remaining: str | None = None


class _JSONClient:
    provider = "provider"
    base_url = ""

    def __init__(self, api_key: str | None = None, *, timeout: float = 15.0, session: Any = None):
        self.api_key = (api_key if api_key is not None else os.getenv(self.env_name, "")).strip()
        if not self.api_key:
            raise ExternalProviderError(f"{self.env_name} is not configured")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _get(self, path: str, *, params: dict[str, Any] | None = None,
             headers: dict[str, str] | None = None) -> ProviderPayload:
        from datetime import datetime, timezone

        try:
            response = self.session.get(
                f"{self.base_url}/{path.lstrip('/')}",
                params=params or {},
                headers=headers or {},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ExternalProviderError(f"{self.provider} network error: {type(exc).__name__}") from exc
        if response.status_code == 429:
            raise ExternalProviderError(f"{self.provider} rate limit/quota reached (HTTP 429)")
        if response.status_code in (401, 403):
            raise ExternalProviderError(f"{self.provider} rejected credentials or plan (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ExternalProviderError(f"{self.provider} returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalProviderError(f"{self.provider} returned invalid JSON") from exc
        return ProviderPayload(
            provider=self.provider,
            endpoint=path,
            data=data,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            quota_remaining=response.headers.get("x-requests-remaining"),
        )


class FootballDataIOClient(_JSONClient):
    provider = "footballdata.io"
    env_name = "FOOTBALLDATA_IO_API"
    base_url = "https://footballdata.io/api/v1"

    def fixtures_today(self, *, league_id: int | None = None, limit: int = 100) -> ProviderPayload:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params: dict[str, Any] = {"limit": limit}
        if league_id is not None:
            params["league_id"] = league_id
        return self._get("fixtures/today", params=params,
                         headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"})

    def fixtures_upcoming(self, *, date_from: str | None = None, date_to: str | None = None,
                          limit: int = 100) -> ProviderPayload:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params: dict[str, Any] = {"limit": limit}
        if date_from:
            params["from"] = date_from
        if date_to:
            params["to"] = date_to
        return self._get("fixtures/upcoming", params=params,
                         headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"})


class SportmonksClient(_JSONClient):
    provider = "sportmonks"
    env_name = "SPORTMONKS_API_KEY"
    base_url = "https://api.sportmonks.com/v3/football"

    def league_search(self, name: str) -> ProviderPayload:
        if not name.strip():
            raise ValueError("league name is required")
        return self._get(
            f"leagues/search/{quote(name.strip())}",
            params={"api_token": self.api_key, "include": "currentSeason"},
        )

    def fixture(self, fixture_id: int, *, include: str = "participants;sidelined.player;sidelined.type;statistics.type") -> ProviderPayload:
        if fixture_id <= 0:
            raise ValueError("fixture_id must be positive")
        return self._get(
            f"fixtures/{fixture_id}",
            params={"api_token": self.api_key, "include": include},
        )

    def fixtures_between(
        self, date_from: str, date_to: str, *, league_ids: list[int],
        include: str = "participants;sidelined;statistics",
    ) -> ProviderPayload:
        if not league_ids or any(int(item) <= 0 for item in league_ids):
            raise ValueError("positive league_ids are required")
        if date_to < date_from:
            raise ValueError("date_to must not precede date_from")
        return self._get(
            f"fixtures/between/{date_from}/{date_to}",
            params={
                "api_token": self.api_key,
                "filters": "fixtureLeagues:" + ",".join(str(int(item)) for item in league_ids),
                "include": include,
                "per_page": 100,
            },
        )

    def team(
        self, team_id: int, *,
        include: str = "sidelined.player;sidelined.type;sidelined.sideline;statistics.details.type;statistics.season;activeSeasons",
        season_id: int | None = None,
    ) -> ProviderPayload:
        if team_id <= 0:
            raise ValueError("team_id must be positive")
        params = {"api_token": self.api_key, "include": include}
        if season_id is not None:
            if season_id <= 0:
                raise ValueError("season_id must be positive")
            params["filters"] = f"teamStatisticSeasons:{season_id}"
        return self._get(f"teams/{team_id}", params=params)

    def fixtures(self, *, page: int = 1, per_page: int = 50) -> ProviderPayload:
        if page < 1 or not 1 <= per_page <= 100:
            raise ValueError("invalid pagination")
        return self._get("fixtures", params={
            "api_token": self.api_key, "page": page, "per_page": per_page,
        })


class TheOddsAPIClient(_JSONClient):
    provider = "the-odds-api"
    env_name = "THE_ODDS_API_KEY"
    base_url = "https://api.the-odds-api.com/v4"

    def sports(self) -> ProviderPayload:
        return self._get("sports", params={"apiKey": self.api_key})

    def soccer_odds(self, sport: str, *, regions: str = "eu", markets: str = "h2h",
                    bookmakers: str | None = None) -> ProviderPayload:
        if not sport.startswith("soccer_"):
            raise ValueError("sport must be a soccer sport key")
        if not regions or not markets:
            raise ValueError("regions and markets are required")
        params: dict[str, Any] = {
            "apiKey": self.api_key, "regions": regions, "markets": markets,
            "oddsFormat": "decimal", "dateFormat": "iso",
        }
        if bookmakers:
            params["bookmakers"] = bookmakers
        return self._get(f"sports/{sport}/odds", params=params)
