"""Provider selection. Business logic depends only on LLMProvider."""

from __future__ import annotations

from agents.base import LLMProvider
from agents.groq import GroqProvider
from agents.mock import MockLLMProvider
from app.core.config import Settings


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "groq":
        return GroqProvider(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.agent_max_retries,
        )
    return MockLLMProvider()
