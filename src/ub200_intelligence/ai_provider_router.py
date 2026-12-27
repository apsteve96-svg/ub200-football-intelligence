"""Free-first AI text/extraction router.

This router is deliberately separate from the numeric prediction engine. Model output
must never be treated as verified match statistics or used as a probability feature.
Only OpenRouter models explicitly ending in :free are enabled by default. NVIDIA NIM
and xAI are opt-in because an API key alone does not establish zero-cost access.
"""
from __future__ import annotations

import os
from typing import Any

import requests


class AIProviderError(RuntimeError):
    """Sanitized provider failure; never includes credentials or request URLs."""


class AIProviderRouter:
    """Try configured text providers in a controlled, cost-aware order."""

    def __init__(self, *, session: Any = None, timeout: float = 25.0):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.session = session or requests.Session()
        self.timeout = timeout

    @staticmethod
    def _enabled(name: str, default: bool = False) -> bool:
        return os.getenv(name, str(default).lower()).strip().lower() in {"1", "true", "yes", "on"}

    def _chat_completion(self, *, provider: str, key_name: str, model_name: str,
                         default_model: str, endpoint: str,
                         extra_headers: dict[str, str] | None = None,
                         require_free_model: bool = False) -> str:
        key = os.getenv(key_name, "").strip()
        if not key:
            raise AIProviderError(f"{provider}: credential not configured")
        model = os.getenv(model_name, default_model).strip()
        if not model:
            raise AIProviderError(f"{provider}: model not configured")
        if require_free_model and not model.endswith(":free"):
            raise AIProviderError("OpenRouter disabled: selected model is not explicitly free")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        headers.update(extra_headers or {})
        try:
            response = self.session.post(
                endpoint, headers=headers,
                json={"model": model, "messages": [{"role": "user", "content": self._prompt}],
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

    def _gemini(self) -> str:
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise AIProviderError("Gemini: credential not configured")
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()
        try:
            response = self.session.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": key},
                json={"contents": [{"parts": [{"text": self._prompt}]}],
                      "generationConfig": {"temperature": 0.1, "maxOutputTokens": 900}},
                timeout=self.timeout,
            )
            if response.status_code == 429:
                raise AIProviderError("Gemini: rate limit or quota reached")
            if response.status_code in (401, 403):
                raise AIProviderError("Gemini: credential or access rejected")
            if response.status_code >= 400:
                raise AIProviderError(f"Gemini: HTTP {response.status_code}")
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
            if not isinstance(text, str) or not text.strip():
                raise AIProviderError("Gemini: empty response")
            return text.strip()
        except AIProviderError:
            raise
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"Gemini: response error ({type(exc).__name__})") from exc

    def generate(self, prompt: str) -> tuple[str, str]:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt cannot be empty")
        self._prompt = prompt.strip()
        providers = []
        if os.getenv("GEMINI_API_KEY", "").strip():
            providers.append(("gemini", self._gemini))
        if (os.getenv("OPENROUTER_API_KEY", "").strip()
                and self._enabled("UB200_ENABLE_OPENROUTER_AI", True)):
            providers.append(("openrouter", lambda: self._chat_completion(
                provider="OpenRouter", key_name="OPENROUTER_API_KEY",
                model_name="OPENROUTER_MODEL", default_model="meta-llama/llama-3.3-70b-instruct:free",
                endpoint="https://openrouter.ai/api/v1/chat/completions",
                extra_headers={"HTTP-Referer": "https://github.com/apsteve96-svg/ub200-football-intelligence",
                               "X-Title": "UB200 Football Intelligence"},
                require_free_model=True)))
        if (os.getenv("NVIDIA_API_KEY", "").strip()
                and self._enabled("UB200_ENABLE_NVIDIA_AI", False)):
            providers.append(("nvidia", lambda: self._chat_completion(
                provider="NVIDIA NIM", key_name="NVIDIA_API_KEY",
                model_name="NVIDIA_MODEL", default_model="meta/llama-3.3-70b-instruct",
                endpoint="https://integrate.api.nvidia.com/v1/chat/completions")))
        if (os.getenv("XAI_API_KEY", "").strip()
                and self._enabled("UB200_ENABLE_XAI_AI", False)):
            providers.append(("xai", lambda: self._chat_completion(
                provider="xAI", key_name="XAI_API_KEY", model_name="XAI_MODEL",
                default_model="grok-3-mini", endpoint="https://api.x.ai/v1/chat/completions")))
        errors = []
        for name, call in providers:
            try:
                return call(), name
            except AIProviderError as exc:
                errors.append(str(exc))
        if not providers:
            raise AIProviderError("No eligible AI provider configured")
        raise AIProviderError("All eligible AI providers failed: " + "; ".join(errors))
