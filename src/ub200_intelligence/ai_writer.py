"""Cost-aware text generation: Gemini free tier first, OpenAI only as explicit fallback."""
from __future__ import annotations

import os
from typing import Any

import requests


class AIProviderError(RuntimeError):
    pass


class MatchTextGenerator:
    def __init__(self, *, session: Any = None, timeout: float = 25.0):
        self.session = session or requests.Session()
        self.timeout = timeout

    def _gemini(self, prompt: str) -> str:
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise AIProviderError("Gemini key not configured")
        model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            response = self.session.post(
                url, params={"key": key},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.25, "maxOutputTokens": 700}},
                timeout=self.timeout,
            )
            if response.status_code == 429:
                raise AIProviderError("Gemini free-tier quota/rate limit reached")
            if response.status_code in (401, 403):
                raise AIProviderError("Gemini rejected key or model access")
            if response.status_code >= 400:
                raise AIProviderError(f"Gemini returned HTTP {response.status_code}")
            payload = response.json()
            return payload["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            if isinstance(exc, AIProviderError):
                raise
            raise AIProviderError(f"Gemini request/response error: {type(exc).__name__}") from exc

    def _openai(self, prompt: str) -> str:
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            raise AIProviderError("OpenAI fallback key not configured")
        model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
        try:
            response = self.session.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.25, "max_tokens": 700},
                timeout=self.timeout,
            )
            if response.status_code >= 400:
                raise AIProviderError(f"OpenAI fallback returned HTTP {response.status_code}")
            return response.json()["choices"][0]["message"]["content"].strip()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            if isinstance(exc, AIProviderError):
                raise
            raise AIProviderError(f"OpenAI request/response error: {type(exc).__name__}") from exc

    def generate(self, prompt: str) -> tuple[str, str]:
        if not prompt.strip():
            raise ValueError("prompt cannot be empty")
        try:
            return self._gemini(prompt), "gemini"
        except AIProviderError as gemini_error:
            if not os.getenv("OPENAI_API_KEY", "").strip():
                raise AIProviderError(f"Gemini unavailable; no paid fallback configured ({gemini_error})") from gemini_error
            return self._openai(prompt), "openai_fallback"
