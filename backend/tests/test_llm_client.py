"""Tests for LLM client using Pytest and real environment configuration."""

import logging
from unittest.mock import MagicMock
import pytest

from app.config import Config, _int_env
from app.utils.llm_client import (
    LLMClient,
    LLMResponseError,
    _SCHEMA_REJECTED,
    _TEMPERATURE_REJECTED,
    _strip_code_fence,
)
from app.utils.logger import get_logger


@pytest.fixture
def llm_client():
    """Fixture providing an initialized LLMClient instance."""
    _SCHEMA_REJECTED.clear()
    _TEMPERATURE_REJECTED.clear()
    yield LLMClient()
    _SCHEMA_REJECTED.clear()
    _TEMPERATURE_REJECTED.clear()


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


def test_chat_json_tolerates_prose_and_raw_newlines(llm_client, monkeypatch):
    """The object is extracted from surrounding prose, and raw newlines inside strings are accepted."""
    monkeypatch.setattr(
        llm_client,
        "chat",
        lambda *args, **kwargs: 'Here is the result:\n{"content": "line one\nline two"}\nHope it helps.',
    )

    result = llm_client.chat_json(messages=[{"role": "user", "content": "return json"}])

    assert result == {"content": "line one\nline two"}


def test_llm_chat_no_choices(llm_client, monkeypatch):
    """Verify chat raises LLMResponseError when OpenAI returns empty choices."""
    mock_resp = MagicMock()
    mock_resp.choices = []
    monkeypatch.setattr(llm_client.client.chat.completions, "create", lambda **kwargs: mock_resp)

    with pytest.raises(LLMResponseError, match="LLM returned no choices"):
        llm_client.chat(messages=[{"role": "user", "content": "hello"}])


def test_chat_with_stop_streams_and_cuts_at_the_first_stop_string(llm_client, monkeypatch):
    """Verify chat with stop streams, cuts the content at the stop string, closes the stream, and sends no stop param."""
    pieces = ['<tool_call>{"name": "x"}</tool', '_call>Result of x: made up', " and more"]
    chunks = [MagicMock(choices=[MagicMock(delta=MagicMock(content=p), finish_reason=None)]) for p in pieces]
    stream = MagicMock()
    stream.__iter__.return_value = iter(chunks)
    sent = {}
    monkeypatch.setattr(llm_client.client.chat.completions, "create", lambda **kw: sent.update(kw) or stream)

    reply = llm_client.chat(messages=[{"role": "user", "content": "hi"}], stop=["</tool_call>"])

    assert reply == '<tool_call>{"name": "x"}'
    assert sent["stream"] is True and "stop" not in sent
    stream.close.assert_called_once()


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


_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status"],
    "properties": {"status": {"type": "string"}},
}


def test_chat_json_sends_strict_json_schema(llm_client, monkeypatch):
    """With json_schema, chat_json requests strict structured output and states the schema in the prompt."""
    captured = {}

    def fake_chat(messages, **kwargs):
        captured.update(kwargs, messages=messages)
        return '{"status": "active"}'

    monkeypatch.setattr(llm_client, "chat", fake_chat)

    result = llm_client.chat_json(
        messages=[{"role": "user", "content": "x"}], json_schema=_SCHEMA, schema_name="probe"
    )

    assert result == {"status": "active"}
    assert captured["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "probe", "schema": _SCHEMA, "strict": True},
    }
    # Providers that ignore response_format still see the schema.
    assert captured["messages"][-1]["role"] == "system"
    assert '"status"' in captured["messages"][-1]["content"]


def test_chat_json_falls_back_to_json_mode_when_schema_rejected(llm_client, monkeypatch):
    """A provider rejecting JSON-schema mode gets a JSON-mode retry carrying the schema in the prompt."""
    import httpx
    from openai import BadRequestError

    calls = []

    def fake_chat(messages, **kwargs):
        calls.append((messages, kwargs["response_format"]))
        if kwargs["response_format"]["type"] == "json_schema":
            response = httpx.Response(400, request=httpx.Request("POST", "http://proxy/v1/chat/completions"))
            raise BadRequestError("json_schema unsupported", response=response, body=None)
        return '{"status": "active"}'

    monkeypatch.setattr(llm_client, "chat", fake_chat)

    result = llm_client.chat_json(messages=[{"role": "user", "content": "x"}], json_schema=_SCHEMA)

    assert result == {"status": "active"}
    assert [fmt["type"] for _, fmt in calls] == ["json_schema", "json_object"]
    fallback_messages = calls[1][0]
    assert fallback_messages[-1]["role"] == "system"
    assert '"status"' in fallback_messages[-1]["content"]

    # The rejection is remembered: later calls, even from a new client, go straight to JSON mode.
    other_client = LLMClient()
    monkeypatch.setattr(other_client, "chat", fake_chat)
    other_client.chat_json(messages=[{"role": "user", "content": "x"}], json_schema=_SCHEMA)
    assert [fmt["type"] for _, fmt in calls] == ["json_schema", "json_object", "json_object"]


def test_chat_retries_without_temperature_when_rejected(llm_client, monkeypatch):
    """A provider rejecting temperature on a reasoning model is retried without temperature and remembered."""
    import httpx
    from openai import BadRequestError

    seen_kwargs = []

    def fake_create(**kwargs):
        seen_kwargs.append(dict(kwargs))
        if "temperature" in kwargs:
            response = httpx.Response(400, request=httpx.Request("POST", "http://proxy/v1/chat/completions"))
            raise BadRequestError(
                "litellm.UnsupportedParamsError: gpt-6-luna doesn't support temperature=0.4 while reasoning is active.",
                response=response,
                body=None,
            )
        mock_choice = MagicMock()
        mock_choice.finish_reason = "stop"
        mock_choice.message.content = "ok"
        mock_resp = MagicMock()
        mock_resp.choices = [mock_choice]
        return mock_resp

    monkeypatch.setattr(llm_client.client.chat.completions, "create", fake_create)

    assert llm_client.chat(messages=[{"role": "user", "content": "hi"}], temperature=0.4) == "ok"
    assert "temperature" in seen_kwargs[0]
    assert "temperature" not in seen_kwargs[1]

    # Subsequent calls for the same (base_url, model) omit temperature immediately.
    other_client = LLMClient()
    monkeypatch.setattr(other_client.client.chat.completions, "create", fake_create)
    assert other_client.chat(messages=[{"role": "user", "content": "again"}], temperature=0.3) == "ok"
    assert len(seen_kwargs) == 3
    assert "temperature" not in seen_kwargs[2]


def test_chat_reraises_unrelated_bad_request_error(llm_client, monkeypatch):
    """BadRequestError unrelated to temperature is not retried or cached as temperature rejection."""
    import httpx
    from openai import BadRequestError

    calls = 0

    def fake_create(**kwargs):
        nonlocal calls
        calls += 1
        response = httpx.Response(400, request=httpx.Request("POST", "http://proxy/v1/chat/completions"))
        raise BadRequestError("context_length_exceeded", response=response, body=None)

    monkeypatch.setattr(llm_client.client.chat.completions, "create", fake_create)

    with pytest.raises(BadRequestError):
        llm_client.chat(messages=[{"role": "user", "content": "hi"}], temperature=0.4)
    assert calls == 1
    assert (llm_client.base_url, llm_client.model) not in _TEMPERATURE_REJECTED


def test_int_env_names_the_bad_variable(monkeypatch):
    monkeypatch.setenv("SIMULATION_MAX_ROUNDS", "many")
    with pytest.raises(ValueError, match="SIMULATION_MAX_ROUNDS"):
        _int_env("SIMULATION_MAX_ROUNDS", 20)
    monkeypatch.setenv("SIMULATION_MAX_ROUNDS", "12")
    assert _int_env("SIMULATION_MAX_ROUNDS", 20) == 12
    monkeypatch.delenv("SIMULATION_MAX_ROUNDS")
    assert _int_env("SIMULATION_MAX_ROUNDS", 20) == 20


def test_loggers_share_one_file_handler():
    first, second = get_logger("audit.first"), get_logger("audit.second")
    file_handlers = {h for h in [*first.handlers, *second.handlers] if isinstance(h, logging.FileHandler)}
    assert len(file_handlers) == 1
