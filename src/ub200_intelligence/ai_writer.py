"""Cost-aware AI text generation; never used as a numeric prediction model."""
from __future__ import annotations

from typing import Any

from .ai_provider_router import AIProviderError, AIProviderRouter


class MatchTextGenerator:
    """Generate evidence-grounded prose through eligible free-first providers."""

    def __init__(self, *, session: Any = None, timeout: float = 25.0):
        self.router = AIProviderRouter(session=session, timeout=timeout)

    def generate(self, prompt: str) -> tuple[str, str]:
        """Return (text, provider); provider failures never trigger paid fallbacks."""
        return self.router.generate(prompt)
