"""Permission-checked Telegram Bot API publisher with no credential logging."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests


@dataclass(frozen=True, slots=True)
class TelegramPublishResult:
    status: str
    message_id: str | None = None
    credential_name: str | None = None
    error: str | None = None


class TelegramPublisher:
    def __init__(self, *, timeout: float = 15.0, session: Any = None):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.session = session or requests.Session()

    def publish(self, channel_id: str, text: str) -> TelegramPublishResult:
        candidates = [
            ("TELEGRAM_BOT_TOKEN", os.getenv("TELEGRAM_BOT_TOKEN", "").strip()),
            ("BOT_TOKEN", os.getenv("TELEGRAM_BOT_TOKEN_LEGACY", "").strip()),
        ]
        candidates = [(name, token) for name, token in candidates if token]
        if not candidates:
            return TelegramPublishResult("failed", error="Telegram token not configured")

        errors = []
        for name, token in candidates:
            token_id, separator, token_secret = token.partition(":")
            if not (separator and token_id.isdecimal() and len(token_secret) >= 20):
                errors.append(f"{name}: invalid token format")
                continue
            base = f"https://api.telegram.org/bot{token}"
            try:
                me_response = self.session.get(f"{base}/getMe", timeout=self.timeout)
                me = me_response.json()
            except (requests.RequestException, ValueError):
                return TelegramPublishResult("unknown", credential_name=name,
                                             error="Telegram getMe network/response uncertainty")
            if me_response.status_code != 200 or not me.get("ok"):
                errors.append(f"{name}: getMe HTTP {me_response.status_code}")
                continue
            bot = me.get("result") or {}
            try:
                chat_response = self.session.get(
                    f"{base}/getChat", params={"chat_id": channel_id}, timeout=self.timeout
                )
                chat = chat_response.json()
            except (requests.RequestException, ValueError):
                return TelegramPublishResult("unknown", credential_name=name,
                                             error="Telegram getChat network/response uncertainty")
            if chat_response.status_code != 200 or not chat.get("ok"):
                errors.append(f"{name}: getChat HTTP {chat_response.status_code}")
                continue
            try:
                member_response = self.session.get(
                    f"{base}/getChatMember",
                    params={"chat_id": channel_id, "user_id": bot.get("id")},
                    timeout=self.timeout,
                )
                member = member_response.json()
            except (requests.RequestException, ValueError):
                return TelegramPublishResult("unknown", credential_name=name,
                                             error="Telegram permission check uncertainty")
            if member_response.status_code != 200 or not member.get("ok"):
                errors.append(f"{name}: membership check HTTP {member_response.status_code}")
                continue
            member_info = member.get("result") or {}
            if member_info.get("status") not in {"administrator", "creator"}:
                errors.append(f"{name}: bot is not channel administrator")
                continue
            if member_info.get("can_post_messages") is not True:
                errors.append(f"{name}: can_post_messages is not granted")
                continue
            try:
                sent_response = self.session.get(
                    f"{base}/sendMessage",
                    params={
                        "chat_id": channel_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": "true",
                    },
                    timeout=self.timeout,
                )
                sent = sent_response.json()
            except (requests.RequestException, ValueError):
                # Do not retry an ambiguous send: Telegram may already have accepted it.
                return TelegramPublishResult("unknown", credential_name=name,
                                             error="Telegram sendMessage outcome uncertain")
            if sent_response.status_code != 200 or not sent.get("ok"):
                description = str(sent.get("description") or "sendMessage rejected")[:140]
                return TelegramPublishResult("failed", credential_name=name,
                                             error=f"Telegram sendMessage HTTP {sent_response.status_code}: {description}")
            message = sent.get("result") or {}
            return TelegramPublishResult(
                "sent", message_id=str(message.get("message_id") or ""),
                credential_name=name,
            )
        return TelegramPublishResult("failed", error="; ".join(errors) or "No usable Telegram token")
