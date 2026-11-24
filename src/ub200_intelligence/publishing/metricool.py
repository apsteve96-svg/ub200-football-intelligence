"""Metricool REST API fallback for confirmed Telegram publication failures."""
from __future__ import annotations

import os
import html
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests


@dataclass(frozen=True, slots=True)
class MetricoolPublishResult:
    status: str
    post_id: str | None = None
    error: str | None = None


class MetricoolPublisher:
    BASE_URL = "https://app.metricool.com/api"

    def __init__(self, *, token: str | None = None, user_id: str | None = None,
                 blog_id: str | None = None, network: str | None = None,
                 timezone_name: str | None = None, timeout: float = 20.0,
                 session: Any = None):
        self.token = (token if token is not None else os.getenv("METRICOOL_API_TOKEN", "")).strip()
        self.user_id = (user_id if user_id is not None else os.getenv("METRICOOL_USER_ID", "")).strip()
        self.blog_id = (blog_id if blog_id is not None else os.getenv("METRICOOL_BLOG_ID", "")).strip()
        self.network = (network if network is not None else os.getenv("METRICOOL_NETWORK", "facebook")).strip().lower()
        self.timezone_name = (
            timezone_name if timezone_name is not None
            else os.getenv("METRICOOL_TIMEZONE", "Africa/Porto-Novo")
        ).strip()
        self.timeout = timeout
        self.session = session or requests.Session()

    def configured(self) -> bool:
        return bool(self.token and self.user_id and self.blog_id)

    @staticmethod
    def _plain_text(message: str) -> str:
        value = re.sub(
            r'<a\\s+href="([^"]+)"[^>]*>(.*?)</a>',
            lambda match: f"{match.group(2)} — {match.group(1)}",
            message,
            flags=re.IGNORECASE | re.DOTALL,
        )
        value = re.sub(r"</?(?:b|i|strong|em)>", "", value, flags=re.IGNORECASE)
        value = re.sub(r"<[^>]+>", "", value)
        return html.unescape(value)

    def schedule(self, selection_date: str, message: str) -> MetricoolPublishResult:
        if not self.configured():
            return MetricoolPublishResult(
                "failed",
                error="Metricool REST API non configurée dans les secrets du workflow",
            )
        if self.network != "facebook":
            return MetricoolPublishResult("failed", error="Réseau Metricool non pris en charge")
        try:
            zone = ZoneInfo(self.timezone_name)
            target_day = date.fromisoformat(selection_date)
        except (ValueError, KeyError):
            return MetricoolPublishResult("failed", error="Date ou fuseau Metricool invalide")
        now = datetime.now(zone)
        publication = datetime.combine(target_day, time(hour=11, minute=0), tzinfo=zone)
        if publication <= now + timedelta(minutes=15):
            publication = now + timedelta(minutes=30)
        body: dict[str, Any] = {
            "publicationDate": {
                "dateTime": publication.strftime("%Y-%m-%dT%H:%M:%S"),
                "timezone": self.timezone_name,
            },
            "text": self._plain_text(message),
            "providers": [{"network": self.network}],
            "autoPublish": True,
            "draft": False,
        }
        if self.network == "facebook":
            body["facebookData"] = {"type": "POST"}
        elif self.network == "instagram":
            # Instagram requires at least one image/video; text-only fallback is forbidden.
            return MetricoolPublishResult(
                "failed", error="Instagram exige un média ; aucun média fiable n'est joint à cette sélection"
            )
        try:
            response = self.session.post(
                f"{self.BASE_URL}/v2/scheduler/posts",
                params={"blogId": self.blog_id, "userId": self.user_id},
                headers={
                    "X-Mc-Auth": self.token,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            return MetricoolPublishResult(
                "unknown", error=f"Metricool réseau incertain ({type(exc).__name__})"
            )
        if response.status_code not in (200, 201):
            return MetricoolPublishResult(
                "failed", error=f"Metricool HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError:
            return MetricoolPublishResult(
                "unknown", error="Metricool a répondu sans JSON exploitable"
            )
        if isinstance(payload, dict) and payload.get("error"):
            return MetricoolPublishResult("failed", error="Metricool a refusé la programmation")
        post_id = None
        if isinstance(payload, dict):
            value = payload.get("id") or payload.get("postId")
            if value is not None:
                post_id = str(value)
            elif isinstance(payload.get("data"), dict):
                value = payload["data"].get("id") or payload["data"].get("postId")
                if value is not None:
                    post_id = str(value)
        return MetricoolPublishResult("scheduled", post_id=post_id)
