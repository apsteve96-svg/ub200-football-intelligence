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

def test_accepts_the_exact_secret_names_configured_by_project_owner(monkeypatch):
    monkeypatch.setenv("OPEN_ROUTER_API", "openrouter-test")
    monkeypatch.setenv("GROK_API", "grok-test")
    monkeypatch.setenv("NVIDIA_API", "nvidia-test")
    monkeypatch.setenv("FREEAI_API", "freeai-test")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert AIProviderRouter._env("OPEN_ROUTER_API", "OPENROUTER_API_KEY") == "openrouter-test"
    assert AIProviderRouter._env("GROK_API", "XAI_API_KEY") == "grok-test"
    assert AIProviderRouter._env("NVIDIA_API", "NVIDIA_API_KEY") == "nvidia-test"
    # FREEAI_API is intentionally not called until its provider endpoint/contract is verified.
    assert AIProviderRouter._env("FREEAI_API") == "freeai-test"
def test_free_ai_is_eligible_by_default_when_key_is_configured(monkeypatch):
    monkeypatch.setenv("FREEAI_API", "freeai-test")
    monkeypatch.delenv("UB200_ENABLE_FREEAI", raising=False)
    router = AIProviderRouter()
    assert router._enabled("UB200_ENABLE_FREEAI", True) is True
    assert router._env("FREEAI_MODEL", default="auto") == "auto"

def test_free_ai_can_be_disabled(monkeypatch):
    monkeypatch.setenv("UB200_ENABLE_FREEAI", "false")
    assert AIProviderRouter._enabled("UB200_ENABLE_FREEAI", True) is False