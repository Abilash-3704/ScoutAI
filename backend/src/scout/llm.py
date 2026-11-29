"""LlmClient adapters: the Anthropic-backed one, and a placeholder used when no key is set."""

import json
import re
from typing import Any

from scout.ports import LlmClient

MAX_TOKENS = 12000  # company extraction returns many Facts + Signals; 2000 truncated the JSON


class LlmError(Exception):
    """The model call failed or returned something unusable. The message is user-safe."""


class LlmNotConfigured(LlmError):
    """No API key is configured."""


class UnconfiguredLlm:
    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]:
        raise LlmNotConfigured(
            "No language model is configured. Set ANTHROPIC_API_KEY (see .env.example) "
            "and restart the api."
        )


class AnthropicLlmClient:
    """Asks Claude for a JSON object. The prompt itself describes the shape; `schema` is
    not enforced by the API here, the caller validates the result."""

    def __init__(self, client: Any) -> None:
        self._client = client  # anthropic.AsyncAnthropic

    async def complete_json(
        self, prompt: str, schema: dict[str, Any], model: str | None = None
    ) -> dict[str, Any]:
        try:
            message = await self._client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as exc:
            raise LlmError("The language model request failed; try again") from exc
        if getattr(message, "stop_reason", None) == "max_tokens":
            raise LlmError("The language model's answer was cut off; try again")
        text = "".join(b.text for b in message.content if getattr(b, "type", "") == "text")
        match = re.search(r"\{.*\}", text, re.DOTALL)
        try:
            parsed = json.loads(match.group(0)) if match else None
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            raise LlmError("The language model did not return JSON; try again")
        return parsed


def build_llm(api_key: str | None) -> LlmClient:
    if not api_key:
        return UnconfiguredLlm()
    from anthropic import AsyncAnthropic

    return AnthropicLlmClient(AsyncAnthropic(api_key=api_key))
