"""Free-first AI text/extraction router.

AI providers are used for evidence-grounded text tasks only, never numeric forecasts.
Credentials accept the project's exact secret names and legacy aliases. Providers
whose free eligibility is not guaranteed remain explicitly opt-in.
"""
from __future__ import annotations

import os
from typing import Any

import requests


class AIProviderError(RuntimeError):
    """Sanitized provider failure; never includes credentials or request URLs."""


class AIProviderRouter:
    def __init__(self, *, session: Any = None, timeout: float = 25.0):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.session = session or requests.Session()
        self.timeout = timeout

    @staticmethod
    def _env(*names: str, default: str = "") -> str:
        for name in names:
            value = os.getenv(name, "").strip()
            if value:
                return value
        return default

    @staticmethod
    def _enabled(name: str, default: bool = False) -> bool:
        return os.getenv(name, str(default).lower()).strip().lower() in {"1", "true", "yes", "on"}

    def _chat_completion(
        self, prompt: str, *, provider: str, key: str, model: str, endpoint: str,
        extra_headers: dict[str, str] | None = None, require_free_model: bool = False,
    ) -> str:
        if not key:
            raise AIProviderError(f"{provider}: credential not configured")
        if not model:
            raise AIProviderError(f"{provider}: model not configured")
        if require_free_model and not model.endswith(":free"):
            raise AIProviderError("OpenRouter disabled: selected model is not explicitly free")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        headers.update(extra_headers or {})
        try:
            response = self.session.post(
                endpoint, headers=headers,
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.1, "max_tokens": 900},
                timeout=self.timeout,
            )
            if response.status_code == 429:
                raise AIProviderError(f"{provider}: rate limit or quota reached")
            if response.status_code in (401, 403):
                raise AIProviderError(f"{provider}: credential or access rejected")
            if response.status_code >= 400:
                raise AIProviderError(f"{provider}: HTTP {response.status_code}")
            content = response.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise AIProviderError(f"{provider}: empty response")
            return content.strip()
        except AIProviderError:
            raise
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"{provider}: response error ({type(exc).__name__})") from exc

    def _free_ai(self, prompt: str) -> str:
        key = self._env("FREEAI_API")
        if not key:
            raise AIProviderError("Free.ai: credential not configured")
        model = self._env("FREEAI_MODEL", default="auto")
        if model != "auto":
            raise AIProviderError("Free.ai disabled: only the documented free auto route is enabled")
        return self._chat_completion(
            prompt, provider="Free.ai", key=key,
            model=model,
            endpoint="https://api.free.ai/v1/chat/completions",
        )

    def _gemini(self, prompt: str) -> str:
        key = self._env("GEMINI_API_KEY")
        model = self._env("GEMINI_MODEL", default="gemini-2.5-flash-lite")
        if not key:
            raise AIProviderError("Gemini: credential not configured")
        try:
            response = self.session.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": key},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.1, "maxOutputTokens": 900}},
                timeout=self.timeout,
            )
            if response.status_code == 429:
                raise AIProviderError("Gemini: rate limit or quota reached")
            if response.status_code in (401, 403):
                raise AIProviderError("Gemini: credential or access rejected")
            if response.status_code >= 400:
                raise AIProviderError(f"Gemini: HTTP {response.status_code}")
            content = response.json()["candidates"][0]["content"]["parts"][0]["text"]
            if not isinstance(content, str) or not content.strip():
                raise AIProviderError("Gemini: empty response")
            return content.strip()
        except AIProviderError:
            raise
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"Gemini: response error ({type(exc).__name__})") from exc

    def generate(self, prompt: str) -> tuple[str, str]:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt cannot be empty")
        prompt = prompt.strip()
        providers = []
        gemini_key = self._env("GEMINI_API_KEY")
        free_ai_key = self._env("FREEAI_API")
        openrouter_key = self._env("OPEN_ROUTER_API", "OPENROUTER_API_KEY")
        nvidia_key = self._env("NVIDIA_API", "NVIDIA_API_KEY")
        xai_key = self._env("GROK_API", "XAI_API_KEY")
        if gemini_key:
            providers.append(("gemini", lambda: self._gemini(prompt)))
        if free_ai_key and self._enabled("UB200_ENABLE_FREEAI", True):
            providers.append(("freeai", lambda: self._free_ai(prompt)))
        if openrouter_key and self._enabled("UB200_ENABLE_OPENROUTER_AI", True):
            providers.append(("openrouter", lambda: self._chat_completion(
                prompt, provider="OpenRouter", key=openrouter_key,
                model=self._env("OPENROUTER_MODEL", default="meta-llama/llama-3.3-70b-instruct:free"),
                endpoint="https://openrouter.ai/api/v1/chat/completions",
                extra_headers={"HTTP-Referer": "https://github.com/apsteve96-svg/ub200-football-intelligence",
                               "X-Title": "UB200 Football Intelligence"},
                require_free_model=True)))
        if nvidia_key and self._enabled("UB200_ENABLE_NVIDIA_AI", True):
            providers.append(("nvidia", lambda: self._chat_completion(
                prompt, provider="NVIDIA NIM", key=nvidia_key,
                model=self._env("NVIDIA_MODEL", default="meta/llama-3.3-70b-instruct"),
                endpoint="https://integrate.api.nvidia.com/v1/chat/completions")))
        if xai_key and self._enabled("UB200_ENABLE_XAI_AI", True):
            providers.append(("xai", lambda: self._chat_completion(
                prompt, provider="xAI", key=xai_key,
                model=self._env("XAI_MODEL", default="grok-3-mini"),
                endpoint="https://api.x.ai/v1/chat/completions")))
        errors = []
        for name, call in providers:
            try:
                return call(), name
            except AIProviderError as exc:
                errors.append(str(exc))
        if not providers:
            raise AIProviderError("No eligible AI provider configured")
        raise AIProviderError("All eligible AI providers failed: " + "; ".join(errors))
