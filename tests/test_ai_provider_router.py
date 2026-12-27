from ub200_intelligence.ai_provider_router import AIProviderError, AIProviderRouter


def test_empty_prompt_is_rejected():
    try:
        AIProviderRouter().generate(" ")
    except ValueError as exc:
        assert "prompt" in str(exc)
    else:
        raise AssertionError("empty prompt should fail")


def test_openrouter_paid_model_is_never_used_by_default(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_MODEL", "some/model")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("UB200_ENABLE_OPENROUTER_AI", "true")
    try:
        AIProviderRouter().generate("summarize this match")
    except AIProviderError as exc:
        assert "not explicitly free" in str(exc)
    else:
        raise AssertionError("non-free OpenRouter model must be rejected")


def test_paid_or_unknown_cost_providers_are_opt_in(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test")
    monkeypatch.setenv("XAI_API_KEY", "test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("UB200_ENABLE_NVIDIA_AI", raising=False)
    monkeypatch.delenv("UB200_ENABLE_XAI_AI", raising=False)
    try:
        AIProviderRouter().generate("summarize this match")
    except AIProviderError as exc:
        assert "No eligible AI provider" in str(exc)
    else:
        raise AssertionError("NVIDIA and xAI must remain opt-in")
