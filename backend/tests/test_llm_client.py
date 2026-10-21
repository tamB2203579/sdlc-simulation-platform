"""Tests for LLM client using Pytest and real environment configuration."""

from unittest.mock import MagicMock
import pytest

from app.config import Config
from app.utils.llm_client import LLMClient, LLMResponseError, _strip_code_fence


@pytest.fixture
def llm_client():
    """Fixture providing an initialized LLMClient instance."""
    return LLMClient()


@pytest.mark.parametrize(
    "raw_input,expected",
    [
        ('```json\n{"project": "Agora"}\n```', '{"project": "Agora"}'),
        ('```\n{"project": "Agora"}\n```', '{"project": "Agora"}'),
        ('{"project": "Agora"}', '{"project": "Agora"}'),
        ('   {"project": "Agora"}   ', '{"project": "Agora"}'),
    ],
)
def test_strip_markdown_code_fences(raw_input, expected):
    """Verify that markdown code fences are cleanly stripped using parametrize."""
    assert _strip_code_fence(raw_input) == expected


def test_llm_client_initialization_with_real_env(llm_client):
    """Verify LLMClient loads API key, base URL, and model from actual .env Config."""
    assert Config.LLM_API_KEY is not None and len(Config.LLM_API_KEY) > 0
    assert Config.LLM_BASE_URL is not None
    assert Config.LLM_MODEL_NAME is not None

    assert llm_client.api_key == Config.LLM_API_KEY
    assert llm_client.base_url == Config.LLM_BASE_URL
    assert llm_client.model == Config.LLM_MODEL_NAME


def test_llm_client_missing_api_key(monkeypatch):
    """Verify LLMClient raises ValueError if LLM_API_KEY is missing."""
    monkeypatch.setattr(Config, "LLM_API_KEY", "")
    with pytest.raises(ValueError, match="LLM_API_KEY is not configured"):
        LLMClient(api_key="")


def test_llm_response_error_structure():
    """Verify LLMResponseError properties, inheritance, and finish_reason handling."""
    err = LLMResponseError("Token limit reached", finish_reason="length")
    assert isinstance(err, ValueError)
    assert str(err) == "Token limit reached"
    assert err.finish_reason == "length"


def test_llm_response_error_on_invalid_json(llm_client, monkeypatch):
    """Verify chat_json raises LLMResponseError when the model outputs malformed JSON or non-dict."""
    monkeypatch.setattr(llm_client, "chat", lambda *args, **kwargs: "not valid json {")
    with pytest.raises(LLMResponseError, match="LLM returned invalid JSON"):
        llm_client.chat_json(messages=[{"role": "user", "content": "return json"}])

    monkeypatch.setattr(llm_client, "chat", lambda *args, **kwargs: '["array_not_object"]')
    with pytest.raises(LLMResponseError, match="LLM JSON response must be an object"):
        llm_client.chat_json(messages=[{"role": "user", "content": "return json"}])


def test_llm_chat_no_choices(llm_client, monkeypatch):
    """Verify chat raises LLMResponseError when OpenAI returns empty choices."""
    mock_resp = MagicMock()
    mock_resp.choices = []
    monkeypatch.setattr(llm_client.client.chat.completions, "create", lambda **kwargs: mock_resp)

    with pytest.raises(LLMResponseError, match="LLM returned no choices"):
        llm_client.chat(messages=[{"role": "user", "content": "hello"}])


def test_llm_chat_truncated_length(llm_client, monkeypatch):
    """Verify chat raises LLMResponseError with finish_reason='length' when truncated."""
    mock_choice = MagicMock()
    mock_choice.finish_reason = "length"
    mock_choice.message.content = "Truncated text..."

    mock_resp = MagicMock()
    mock_resp.choices = [mock_choice]
    monkeypatch.setattr(llm_client.client.chat.completions, "create", lambda **kwargs: mock_resp)

    with pytest.raises(LLMResponseError, match="LLM output was truncated at the token limit") as exc_info:
        llm_client.chat(messages=[{"role": "user", "content": "hello"}])
    assert exc_info.value.finish_reason == "length"


def test_llm_chat_custom_parameters(llm_client, monkeypatch):
    """Verify custom temperature, max_tokens, and response_format are forwarded to create."""
    captured_kwargs = {}

    def mock_create(**kwargs):
        captured_kwargs.update(kwargs)
        mock_choice = MagicMock()
        mock_choice.finish_reason = "stop"
        mock_choice.message.content = '{"ok": true}'
        mock_resp = MagicMock()
        mock_resp.choices = [mock_choice]
        return mock_resp

    monkeypatch.setattr(llm_client.client.chat.completions, "create", mock_create)

    result = llm_client.chat(
        messages=[{"role": "user", "content": "ping"}],
        temperature=0.1,
        max_tokens=256,
        response_format={"type": "json_object"},
    )
    assert result == '{"ok": true}'
    assert captured_kwargs["temperature"] == 0.1
    assert captured_kwargs["max_tokens"] == 256
    assert captured_kwargs["response_format"] == {"type": "json_object"}


def test_live_chat_completion(llm_client):
    """Execute a real, live chat completion using the configured LLM."""
    response = llm_client.chat(
        messages=[{"role": "user", "content": "Respond with the single word: READY"}],
        max_tokens=256,
    )
    assert isinstance(response, str)
    assert len(response.strip()) > 0


def test_live_chat_json_completion(llm_client):
    """Execute a real, live structured JSON request using the configured LLM."""
    result = llm_client.chat_json(
        messages=[{"role": "user", "content": "Return a JSON object with key 'status' and value 'active'"}],
        max_tokens=100,
    )
    assert isinstance(result, dict)
    assert result.get("status") == "active"
