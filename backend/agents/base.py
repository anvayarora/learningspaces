"""Provider-independent agent interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class AgentError(Exception):
    """Base class for agent failures that the API can map to a response."""


class AgentTimeout(AgentError):
    pass


class AgentInvalidOutput(AgentError):
    pass


class AgentUnavailable(AgentError):
    pass


class AgentRateLimited(AgentError):
    pass


class LLMProvider(ABC):
    """An LLM backend. Business logic must only depend on this interface."""

    name: str
    model: str

    @abstractmethod
    async def generate_structured(
        self,
        *,
        task: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        """Return a validated structured output or raise an AgentError."""

    @property
    def available(self) -> bool:
        return True
