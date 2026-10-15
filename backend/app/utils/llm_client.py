"""LLM client wrapper."""

import json
import logging
from typing import Any, Dict, List, Optional

from openai import OpenAI

from app.config import Config


logger = logging.getLogger(__name__)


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
    ) -> str:
        """Send a chat request and return the response text."""

        kwargs: Dict[str, Any] = {"model": self.model, "messages": messages}
        if temperature is not None:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format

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

    def chat_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: Optional[int] = 4096,
    ) -> Dict[str, Any]:
        """Send a chat request in JSON mode and return the parsed object."""

        content = self.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        try:
            value = json.loads(content)
        except json.JSONDecodeError as error:
            raise LLMResponseError(f"LLM returned invalid JSON: {error}") from error

        if not isinstance(value, dict):
            raise LLMResponseError("LLM JSON response must be an object")
        return value
