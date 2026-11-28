"""LLM client wrapper."""

import json
import logging
import time
from typing import Any, Dict, List, Optional

from openai import BadRequestError, OpenAI

from app.config import Config


logger = logging.getLogger(__name__)

# (base_url, model) pairs whose provider rejected json_schema or temperature; skip them for the rest of the process.
_SCHEMA_REJECTED: set = set()
_TEMPERATURE_REJECTED: set = set()

_TEMPERATURE_UNSUPPORTED_HINTS = (
    "unsupported",
    "doesn't support",
    "does not support",
    "not supported",
    "only temperature",
    "may only be set",
)


def _is_temperature_unsupported(error: BadRequestError) -> bool:
    """True when the provider rejected the temperature parameter (e.g. reasoning models)."""
    message = str(error).lower()
    return "temperature" in message and any(hint in message for hint in _TEMPERATURE_UNSUPPORTED_HINTS)


class LLMResponseError(ValueError):
    """Raised when the model response cannot be used."""

    def __init__(self, message: str, *, finish_reason: Optional[str] = None):
        super().__init__(message)
        self.finish_reason = finish_reason


def _strip_code_fence(text: str) -> str:
    """Remove a single outer Markdown code fence, if the model added one."""

    cleaned = text.strip()
    if not cleaned.startswith("```"):
        return cleaned

    # Drop the opening fence line (``` or ```lang) ...
    newline = cleaned.find("\n")
    cleaned = cleaned[newline + 1:] if newline != -1 else cleaned[3:]
    # ... and the closing fence, if present.
    if cleaned.rstrip().endswith("```"):
        cleaned = cleaned.rstrip()[:-3]
    return cleaned.strip()


def _parse_json_object(text: str) -> Any:
    """Parse JSON, tolerating raw control characters in strings and prose around the object."""

    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError:
        # Fall back to the outermost {...} span when the model wraps it in prose.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start:end + 1], strict=False)


class LLMClient:
    """LLM client returning text or a parsed JSON object."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.api_key = api_key or Config.LLM_API_KEY
        self.base_url = base_url or Config.LLM_BASE_URL
        self.model = model or Config.LLM_MODEL_NAME

        if not self.api_key:
            raise ValueError("LLM_API_KEY is not configured")

        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = 4096,
        response_format: Optional[Dict] = None,
        stop: Optional[List[str]] = None,
    ) -> str:
        """Send a chat request and return the response text."""

        key = (self.base_url, self.model)
        kwargs: Dict[str, Any] = {"model": self.model, "messages": messages}
        if temperature is not None and key not in _TEMPERATURE_REJECTED:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format

        try:
            return self._send_chat(kwargs, stop)
        except BadRequestError as error:
            if "temperature" not in kwargs or not _is_temperature_unsupported(error):
                raise
            logger.warning(
                "Temperature rejected by provider for %s, omitting temperature from now on: %s",
                self.model,
                error,
            )
            _TEMPERATURE_REJECTED.add(key)
            kwargs.pop("temperature", None)
            return self._send_chat(kwargs, stop)

    def _send_chat(self, kwargs: Dict[str, Any], stop: Optional[List[str]]) -> str:
        if stop:
            return self._chat_until(kwargs, stop)

        response = self.client.chat.completions.create(**kwargs)
        choices = response.choices or []
        if not choices:
            raise LLMResponseError("LLM returned no choices")

        choice = choices[0]
        if choice.finish_reason == "length":
            raise LLMResponseError(
                "LLM output was truncated at the token limit",
                finish_reason="length",
            )
        return _strip_code_fence(choice.message.content or "")

    def _chat_until(self, kwargs: Dict[str, Any], stop: List[str]) -> str:
        """Stream the reply and cut it at the first stop string in the content, closing the stream there."""
        # Not the API stop parameter: reasoning models' providers match it inside the reasoning and return nothing.
        stream = self.client.chat.completions.create(**kwargs, stream=True)
        text, finish, seen = "", None, False
        try:
            for chunk in stream:
                if not chunk.choices:
                    continue
                seen = True
                choice = chunk.choices[0]
                text += (choice.delta.content if choice.delta else None) or ""
                finish = choice.finish_reason or finish
                cuts = [i for s in stop if (i := text.find(s)) >= 0]
                if cuts:
                    return _strip_code_fence(text[: min(cuts)])
        finally:
            stream.close()
        if not seen:
            raise LLMResponseError("LLM returned no choices")
        if finish == "length":
            raise LLMResponseError("LLM output was truncated at the token limit", finish_reason="length")
        return _strip_code_fence(text)

    def chat_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: Optional[int] = 4096,
        json_schema: Optional[Dict[str, Any]] = None,
        schema_name: str = "response",
    ) -> Dict[str, Any]:
        """Request a JSON object, optionally constrained by json_schema (also stated in the prompt)."""

        if json_schema is None:
            content = self.chat(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
        else:
            schema_messages = [
                *messages,
                {
                    "role": "system",
                    "content": "Return one JSON object matching this JSON schema:\n"
                    + json.dumps(json_schema, ensure_ascii=False),
                },
            ]
            key = (self.base_url, self.model)
            content = None
            if key not in _SCHEMA_REJECTED:
                try:
                    content = self.chat(
                        schema_messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_format={
                            "type": "json_schema",
                            "json_schema": {
                                "name": schema_name,
                                "schema": json_schema,
                                "strict": True,
                            },
                        },
                    )
                except BadRequestError as error:
                    logger.warning(
                        "Structured output rejected by provider, using JSON mode from now on: %s",
                        error,
                    )
                    _SCHEMA_REJECTED.add(key)
            if content is None:
                content = self.chat(
                    schema_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                )
        try:
            value = _parse_json_object(content)
        except json.JSONDecodeError as error:
            raise LLMResponseError(f"LLM returned invalid JSON: {error}") from error

        if not isinstance(value, dict):
            raise LLMResponseError("LLM JSON response must be an object")
        return value

    def chat_json_with_retry(
        self,
        messages: List[Dict[str, str]],
        *,
        json_schema: Optional[Dict[str, Any]] = None,
        schema_name: str = "response",
        max_attempts: int = 3,
        temperature: float = 0.7,
        max_tokens: Optional[int] = 4096,
    ) -> Dict[str, Any]:
        """Call chat_json with backoff retries, lowering temperature by 0.1 per attempt."""

        delay = 0.5
        last_error: Optional[Exception] = None

        for attempt in range(1, max_attempts + 1):
            attempt_temperature = max(0.0, round(temperature - 0.1 * (attempt - 1), 2))
            try:
                return self.chat_json(
                    messages=messages,
                    temperature=attempt_temperature,
                    max_tokens=max_tokens,
                    json_schema=json_schema,
                    schema_name=schema_name,
                )
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "LLM chat_json attempt %d/%d failed: %s",
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts:
                    time.sleep(delay)
                    delay *= 2.0

        raise last_error or RuntimeError("LLM request failed after retries")
