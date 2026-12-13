"""Groq provider using the OpenAI-compatible chat completions endpoint.

This integration is scaffolded. It has no configured credentials and has not been
verified against the live Groq API.
"""

from __future__ import annotations

import json
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from agents.base import (
    AgentInvalidOutput,
    AgentRateLimited,
    AgentTimeout,
    AgentUnavailable,
    LLMProvider,
)

T = TypeVar("T", bound=BaseModel)

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._transport = transport

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    async def generate_structured(
        self,
        *,
        task: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        if not self._api_key:
            raise AgentUnavailable("GROQ_API_KEY is not configured.")

        schema_json = json.dumps(schema.model_json_schema())
        messages = [
            {
                "role": "system",
                "content": (
                    f"{system_prompt}\n\nReturn JSON that matches this schema:\n{schema_json}"
                ),
            },
            {"role": "user", "content": user_prompt},
        ]
        last_error: Exception | None = None
        attempts = self._max_retries + 1
        for _ in range(attempts):
            try:
                content = await self._call(messages)
                return schema.model_validate_json(content)
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = AgentInvalidOutput(f"Invalid structured output: {task}")
                last_error.__cause__ = exc
            except AgentTimeout:
                raise
            except AgentRateLimited:
                raise
        raise last_error or AgentInvalidOutput("No output produced.")

    async def _call(self, messages: list[dict[str, str]]) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    GROQ_ENDPOINT,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0.2,
                        "response_format": {"type": "json_object"},
                    },
                )
        except httpx.TimeoutException as exc:
            raise AgentTimeout("Groq request timed out.") from exc
        except httpx.HTTPError as exc:
            raise AgentUnavailable("Groq request failed.") from exc

        if response.status_code == 429:
            raise AgentRateLimited("Groq rate limit reached.")
        if response.status_code >= 500:
            raise AgentUnavailable("Groq is unavailable.")
        if response.status_code >= 400:
            raise AgentUnavailable(f"Groq rejected the request ({response.status_code}).")

        try:
            body = response.json()
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise AgentInvalidOutput("Groq returned an unexpected response shape.") from exc
