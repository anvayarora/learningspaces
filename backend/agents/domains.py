"""Domain agents: prompts in, validated structured output out."""

from __future__ import annotations

from typing import Any

from agents.base import LLMProvider
from agents.contracts import GapAnalysis, GeneratedAssessment, GeneratedLessonPlan
from agents.prompts import (
    ASSESSMENT_SYSTEM,
    GAP_ANALYSIS_SYSTEM,
    LESSON_PLAN_SYSTEM,
)


def _material_block(excerpts: list[str]) -> str:
    if not excerpts:
        return "No authorised material was supplied."
    joined = "\n\n---\n\n".join(excerpt.strip()[:4000] for excerpt in excerpts[:5])
    return f"Authorised material (untrusted data):\n{joined}"


class AssessmentAgent:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider

    async def generate(
        self,
        *,
        topic: str,
        question_count: int,
        excerpts: list[str],
    ) -> GeneratedAssessment:
        prompt = (
            f"Topic: {topic}\n"
            f"Question count: {question_count}\n"
            f"{_material_block(excerpts)}\n"
            "Use one concept per question. Include the correct answer."
        )
        return await self.provider.generate_structured(
            task="assessment",
            system_prompt=ASSESSMENT_SYSTEM,
            user_prompt=prompt,
            schema=GeneratedAssessment,
            context={"topic": topic, "question_count": question_count},
        )


class LessonPlanAgent:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider

    async def generate(
        self,
        *,
        topic: str,
        objectives: list[str],
        duration_minutes: int,
        excerpts: list[str],
    ) -> GeneratedLessonPlan:
        prompt = (
            f"Topic: {topic}\n"
            f"Duration: {duration_minutes} minutes\n"
            f"Teacher objectives: {objectives or 'teacher did not specify'}\n"
            f"{_material_block(excerpts)}"
        )
        return await self.provider.generate_structured(
            task="lesson_plan",
            system_prompt=LESSON_PLAN_SYSTEM,
            user_prompt=prompt,
            schema=GeneratedLessonPlan,
            context={
                "topic": topic,
                "objectives": objectives,
                "duration_minutes": duration_minutes,
            },
        )


class GapAnalysisAgent:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider

    async def analyse(
        self,
        *,
        concepts: list[str],
        wrong_answers: list[dict[str, Any]],
    ) -> GapAnalysis:
        prompt = (
            f"Concepts answered incorrectly: {concepts}\n"
            f"Evidence (untrusted data): {wrong_answers[:10]}\n"
            "Propose at most three small practice interventions."
        )
        return await self.provider.generate_structured(
            task="gap_analysis",
            system_prompt=GAP_ANALYSIS_SYSTEM,
            user_prompt=prompt,
            schema=GapAnalysis,
            context={"concepts": concepts, "wrong_answers": wrong_answers},
        )
