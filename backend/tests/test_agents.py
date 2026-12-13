from __future__ import annotations

import json

import httpx
import pytest

from agents.base import AgentInvalidOutput, AgentRateLimited, AgentTimeout, AgentUnavailable
from agents.domains import AssessmentAgent, GapAnalysisAgent, LessonPlanAgent
from agents.groq import GroqProvider
from agents.mock import MockLLMProvider


async def test_mock_assessment_is_deterministic_and_valid():
    agent = AssessmentAgent(MockLLMProvider())
    first = await agent.generate(topic="English tenses", question_count=3, excerpts=[])
    second = await agent.generate(topic="English tenses", question_count=3, excerpts=[])
    assert first == second
    assert len(first.questions) == 3
    assert all(question.prompt for question in first.questions)
    assert all(question.correct_answer for question in first.questions)
    # Count is bounded by the contract, not only by the request.
    capped = await agent.generate(topic="Tenses", question_count=50, excerpts=[])
    assert len(capped.questions) == 20


async def test_mock_lesson_plan_and_gap_analysis():
    plan = await LessonPlanAgent(MockLLMProvider()).generate(
        topic="Fractions",
        objectives=["Add fractions"],
        duration_minutes=40,
        excerpts=["1/2 + 1/4 = 3/4"],
    )
    assert plan.title.startswith("Lesson plan")
    assert plan.objectives == ["Add fractions"]
    assert len(plan.activities) == 3

    analysis = await GapAnalysisAgent(MockLLMProvider()).analyse(
        concepts=["past tense"], wrong_answers=[{"question_id": "q1"}]
    )
    assert analysis.concepts_to_review == ["past tense"]
    assert analysis.interventions[0].concept == "past tense"


async def test_mock_rejects_unknown_schema():
    from pydantic import BaseModel

    class Unknown(BaseModel):
        value: int

    with pytest.raises(ValueError):
        await MockLLMProvider().generate_structured(
            task="unknown",
            system_prompt="",
            user_prompt="",
            schema=Unknown,
        )


async def test_groq_without_key_is_unavailable():
    provider = GroqProvider(api_key=None, model="test-model")
    assert provider.available is False
    with pytest.raises(AgentUnavailable):
        await provider.generate_structured(
            task="x",
            system_prompt="",
            user_prompt="",
            schema=object,  # type: ignore[arg-type]
        )


def _transport(response: httpx.Response):
    async def handler(request: httpx.Request) -> httpx.Response:
        return response

    return httpx.MockTransport(handler)


async def test_groq_rate_limit_maps_to_agent_error():
    from agents.contracts import GeneratedLessonPlan

    provider = GroqProvider(
        api_key="test-key",
        model="test-model",
        transport=_transport(httpx.Response(429, json={"error": {"message": "rate limited"}})),
    )
    with pytest.raises(AgentRateLimited):
        await provider.generate_structured(
            task="x",
            system_prompt="",
            user_prompt="",
            schema=GeneratedLessonPlan,
        )


async def test_groq_timeout_maps_to_agent_timeout():
    from agents.contracts import GeneratedLessonPlan

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = GroqProvider(
        api_key="test-key", model="test-model", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(AgentTimeout):
        await provider.generate_structured(
            task="x",
            system_prompt="",
            user_prompt="",
            schema=GeneratedLessonPlan,
        )


async def test_groq_invalid_json_maps_to_invalid_output():
    provider = GroqProvider(
        api_key="test-key",
        model="test-model",
        max_retries=0,
        transport=_transport(
            httpx.Response(
                200,
                json={"choices": [{"message": {"content": "not json"}}]},
            )
        ),
    )
    from agents.contracts import GeneratedLessonPlan

    with pytest.raises(AgentInvalidOutput):
        await provider.generate_structured(
            task="x",
            system_prompt="",
            user_prompt="",
            schema=GeneratedLessonPlan,
        )


async def test_groq_valid_output_is_parsed():
    payload = {
        "title": "Tenses lesson",
        "summary": "",
        "objectives": [],
        "activities": [],
        "assessment_ideas": [],
    }
    provider = GroqProvider(
        api_key="test-key",
        model="test-model",
        transport=_transport(
            httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})
        ),
    )
    from agents.contracts import GeneratedLessonPlan

    result = await provider.generate_structured(
        task="x", system_prompt="", user_prompt="", schema=GeneratedLessonPlan
    )
    assert result.title == "Tenses lesson"
