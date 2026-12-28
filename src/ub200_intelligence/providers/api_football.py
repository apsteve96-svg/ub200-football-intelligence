"""API-Football (API-Sports v3) structured football data adapter.

Provides fixture identifiers, injuries, standings and season team statistics.
All responses retain provider provenance; no RSS headline is promoted to a confirmed injury.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import requests


class APIFootballError(RuntimeError):
    """Sanitized API-Football error; never includes credentials or full request URLs."""


LEAGUE_IDS = {
    "PL": 39, "ELC": 40, "BL1": 78, "SA": 135, "PD": 140,
    "FL1": 61, "DED": 88, "PPL": 94, "BSA": 71,
    "CL": 2, "WC": 1, "EC": 4,
}


@dataclass(frozen=True, slots=True)
class APIFootballPayload:
    endpoint: str
    data: list[dict[str, Any]]
    retrieved_at: str
    requests_remaining: str | None = None
    paging: dict[str, Any] | None = None


class APIFootballClient:
    BASE_URL = "https://v3.football.api-sports.io"

    def __init__(self, api_key: str | None = None, *, timeout: float = 18.0, session: Any = None, min_interval_seconds: float = 6.5):
        self.api_key = (api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY", "")).strip()
        if not self.api_key:
            raise APIFootballError("API_FOOTBALL_KEY is not configured")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        self.timeout = timeout
        self.min_interval_seconds = min_interval_seconds
        self._last_request_at: float | None = None
        self.allowed_season_min: int | None = None
        self.allowed_season_max: int | None = None
        self.session = session or requests.Session()
        self.requests_remaining: str | None = None

    def _get(self, endpoint: str, params: dict[str, Any] | None = None) -> APIFootballPayload:
        if self._last_request_at is not None and self.min_interval_seconds:
            elapsed = time.monotonic() - self._last_request_at
            wait = self.min_interval_seconds - elapsed
            if wait > 0:
                time.sleep(wait)
        self._last_request_at = time.monotonic()
        try:
            response = self.session.get(
                f"{self.BASE_URL}/{endpoint.lstrip('/')}",
                headers={"x-apisports-key": self.api_key},
                params=params or {},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise APIFootballError(f"API-Football network error: {type(exc).__name__}") from exc
        self.requests_remaining = (
            response.headers.get("x-ratelimit-requests-remaining")
            or response.headers.get("X-RateLimit-Requests-Remaining")
        )
        if response.status_code == 429:
            raise APIFootballError("API-Football daily/minute quota reached (HTTP 429)")
        if response.status_code in (401, 403):
            raise APIFootballError(f"API-Football rejected credentials or plan (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise APIFootballError(f"API-Football returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise APIFootballError("API-Football returned invalid JSON") from exc
        errors = payload.get("errors") if isinstance(payload, dict) else None
        if errors:
            # Remember provider-reported free-plan season restrictions to avoid repeated denied calls.
            plan_message = str(errors.get("plan") or "") if isinstance(errors, dict) else ""
            season_range = re.search(r"try from (\d{4}) to (\d{4})", plan_message, re.IGNORECASE)
            if season_range:
                self.allowed_season_min = int(season_range.group(1))
                self.allowed_season_max = int(season_range.group(2))
            # Include only bounded non-secret diagnostic values; never expose auth/key fields.
            if isinstance(errors, dict):
                safe = [
                    f"{key}={str(value)[:120]}"
                    for key, value in errors.items()
                    if str(key).lower() not in {"token", "key", "apikey", "authorization", "api_key"}
                ]
                detail = "; ".join(safe) or "provider validation error"
            else:
                detail = "provider validation error"
            raise APIFootballError(f"API-Football validation error: {detail}")
        rows = payload.get("response") if isinstance(payload, dict) else None
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            raise APIFootballError("API-Football response has an unexpected shape")
        return APIFootballPayload(
            endpoint=endpoint,
            data=rows,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            requests_remaining=self.requests_remaining,
            paging=payload.get("paging") if isinstance(payload, dict) else None,
        )

    def season_allowed(self, season: int) -> bool:
        if self.allowed_season_min is None or self.allowed_season_max is None:
            return True
        return self.allowed_season_min <= season <= self.allowed_season_max

    def check_account(self) -> APIFootballPayload:
        return self._get("status")

    def league_info(self, competition: str) -> APIFootballPayload:
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        return self._get("leagues", {"id": league})

    def fixtures(self, competition: str, *, season: int, date_from: date, date_to: date) -> APIFootballPayload:
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        if date_to < date_from:
            raise ValueError("date_to must not precede date_from")
        return self._get("fixtures", {
            "league": league, "season": season,
            "from": date_from.isoformat(), "to": date_to.isoformat(),
            "timezone": "Africa/Porto-Novo",
        })

    def injuries(self, competition: str, *, season: int) -> APIFootballPayload:
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        return self._get("injuries", {"league": league, "season": season})

    def standings(self, competition: str, *, season: int) -> APIFootballPayload:
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        return self._get("standings", {"league": league, "season": season})

    def team_statistics(self, competition: str, *, season: int, team_id: int) -> APIFootballPayload:
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        return self._get("teams/statistics", {
            "league": league, "season": season, "team": team_id,
        })

    def fixtures_by_date(self, match_date: date) -> APIFootballPayload:
        """Fetch all fixtures on a local calendar date without a season filter."""
        return self._get("fixtures", {
            "date": match_date.isoformat(),
            "timezone": "Africa/Porto-Novo",
        })

    def injuries_by_date(self, match_date: date) -> APIFootballPayload:
        """Fetch reported player unavailability for fixtures on one date across leagues."""
        return self._get("injuries", {
            "date": match_date.isoformat(),
            "timezone": "Africa/Porto-Novo",
        })

    def odds_by_date(self, match_date: date, *, page: int = 1) -> APIFootballPayload:
        """Fetch pre-match odds for all competitions on one calendar date."""
        if page < 1:
            raise ValueError("page must be positive")
        return self._get("odds", {
            "date": match_date.isoformat(),
            "page": page,
        })

    def fixture_lineups(self, fixture_id: int) -> APIFootballPayload:
        """Fetch the provider-published starting XI and substitutes for a fixture."""
        if fixture_id <= 0:
            raise ValueError("fixture_id must be positive")
        return self._get("fixtures/lineups", {"fixture": fixture_id})

    def player_statistics(
        self, competition: str, *, season: int, team_id: int, page: int = 1
    ) -> APIFootballPayload:
        """Fetch season-to-date player statistics for one provider team."""
        league = LEAGUE_IDS.get(competition.upper())
        if league is None:
            raise ValueError(f"Unsupported competition: {competition}")
        if team_id <= 0 or page < 1:
            raise ValueError("team_id and page must be positive")
        return self._get("players", {
            "league": league, "season": season, "team": team_id, "page": page,
        })

    def fixture_statistics(self, fixture_id: int) -> APIFootballPayload:
        if fixture_id <= 0:
            raise ValueError("fixture_id must be positive")
        return self._get("fixtures/statistics", {"fixture": fixture_id})
