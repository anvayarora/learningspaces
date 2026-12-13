"""Map provider errors to API errors without leaking provider details."""

from __future__ import annotations

from agents.base import (
    AgentInvalidOutput,
    AgentRateLimited,
    AgentTimeout,
    AgentUnavailable,
)
from app.core.errors import AppError, ProviderUnavailable


class AgentTimedOut(AppError):
    status_code = 504
    code = "agent_timeout"
    message = "The AI provider did not respond in time. Try again later."


class AgentOutputInvalid(AppError):
    status_code = 502
    code = "agent_invalid_output"
    message = "The AI provider returned output that failed validation."


class AgentBusy(AppError):
    status_code = 429
    code = "agent_rate_limited"
    message = "The AI provider is rate limited. Try again later."


def map_agent_error(exc: Exception) -> AppError:
    if isinstance(exc, AgentTimeout):
        return AgentTimedOut()
    if isinstance(exc, AgentRateLimited):
        return AgentBusy()
    if isinstance(exc, AgentInvalidOutput):
        return AgentOutputInvalid()
    if isinstance(exc, AgentUnavailable):
        return ProviderUnavailable(str(exc))
    return AgentOutputInvalid("The AI request failed.")
