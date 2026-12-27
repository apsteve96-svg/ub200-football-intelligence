from ub200_intelligence.ai_provider_router import AIProviderError, AIProviderRouter


class MockResponse:
    def __init__(self, data, status=200):
        self.data = data
        self.status_code = status
    def json(self):
        return self.data


class MockSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def test_empty_prompt_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="prompt"):
        AIProviderRouter().generate(" ")


def test_openrouter_paid_model_is_never_used_by_default(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_MODEL", "some/model")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("UB200_ENABLE_OPENROUTER_AI", "true")
    import pytest
    with pytest.raises(AIProviderError, match="not explicitly free"):
        AIProviderRouter().generate("summarize this match")


def test_nvidia_and_grok_free_keys_are_used_as_fallbacks_by_default(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("FREEAI_API", raising=False)
    monkeypatch.delenv("OPEN_ROUTER_API", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("NVIDIA_API", "nvidia-secret")
    monkeypatch.setenv("GROK_API", "grok-secret")
    monkeypatch.delenv("UB200_ENABLE_NVIDIA_AI", raising=False)
    monkeypatch.delenv("UB200_ENABLE_XAI_AI", raising=False)
    session = MockSession([
        MockResponse({}, status=429),
        MockResponse({"choices": [{"message": {"content": "grok fallback"}}]}),
    ])
    result = AIProviderRouter(session=session).generate("summarize this match")
    assert result == ("grok fallback", "xai")
    assert session.calls[0][0] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert session.calls[1][0] == "https://api.x.ai/v1/chat/completions"


def test_nvidia_and_grok_can_be_disabled_explicitly(monkeypatch):
    monkeypatch.setenv("NVIDIA_API", "nvidia-secret")
    monkeypatch.setenv("GROK_API", "grok-secret")
    monkeypatch.setenv("UB200_ENABLE_NVIDIA_AI", "false")
    monkeypatch.setenv("UB200_ENABLE_XAI_AI", "false")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("FREEAI_API", raising=False)
    monkeypatch.delenv("OPEN_ROUTER_API", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    import pytest
    with pytest.raises(AIProviderError, match="No eligible AI provider"):
        AIProviderRouter().generate("summarize this match")


def test_accepts_exact_secret_names_configured_by_project_owner(monkeypatch):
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
    assert AIProviderRouter._env("FREEAI_API") == "freeai-test"


def test_free_ai_uses_official_openai_compatible_endpoint_and_auto_route(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("FREEAI_API", "freeai-secret")
    monkeypatch.delenv("UB200_ENABLE_FREEAI", raising=False)
    session = MockSession([MockResponse({"choices": [{"message": {"content": "verified"}}]})])
    result = AIProviderRouter(session=session).generate("analyse")
    assert result == ("verified", "freeai")
    url, request = session.calls[0]
    assert url == "https://api.free.ai/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer freeai-secret"
    assert request["json"]["model"] == "auto"
    assert request["json"]["messages"][0]["content"] == "analyse"


def test_free_ai_can_be_disabled(monkeypatch):
    monkeypatch.setenv("FREEAI_API", "freeai-secret")
    monkeypatch.setenv("UB200_ENABLE_FREEAI", "false")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    import pytest
    with pytest.raises(AIProviderError, match="No eligible AI provider"):
        AIProviderRouter().generate("analyse")


def test_gemini_quota_failure_falls_back_to_free_ai(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")
    monkeypatch.setenv("FREEAI_API", "freeai-secret")
    session = MockSession([
        MockResponse({}, status=429),
        MockResponse({"choices": [{"message": {"content": "fallback ok"}}]}),
    ])
    result = AIProviderRouter(session=session).generate("analyse")
    assert result == ("fallback ok", "freeai")
    assert len(session.calls) == 2
    assert session.calls[1][0] == "https://api.free.ai/v1/chat/completions"


def test_free_ai_rejects_non_auto_models_to_prevent_paid_route_use(monkeypatch):
    monkeypatch.setenv("FREEAI_API", "freeai-secret")
    monkeypatch.setenv("FREEAI_MODEL", "premium-model")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    import pytest
    with pytest.raises(AIProviderError, match="only the documented free auto route"):
        AIProviderRouter().generate("analyse")
