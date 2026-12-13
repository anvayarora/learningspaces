"""Deterministic mock provider for local development and unit tests.

It produces valid structured output without network access. Output depends only
on the task context, so tests can assert exact values.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from agents.base import LLMProvider
from agents.contracts import (
    GapAnalysis,
    GeneratedActivity,
    GeneratedAssessment,
    GeneratedLessonPlan,
    GeneratedQuestion,
    SuggestedIntervention,
)

T = TypeVar("T", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    name = "mock"
    model = "mock-deterministic-v1"

    async def generate_structured(
        self,
        *,
        task: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        context = context or {}
        if schema is GeneratedAssessment:
            return self._assessment(context)  # type: ignore[return-value]
        if schema is GeneratedLessonPlan:
            return self._lesson_plan(context)  # type: ignore[return-value]
        if schema is GapAnalysis:
            return self._gap_analysis(context)  # type: ignore[return-value]
        raise ValueError(f"Mock provider has no fixture for schema {schema.__name__}")

    @staticmethod
    def _assessment(context: dict[str, Any]) -> GeneratedAssessment:
        topic = str(context.get("topic", "the lesson topic")).strip() or "the lesson topic"
        count = int(context.get("question_count", 5))
        questions = [
            GeneratedQuestion(
                prompt=f"Question {index}: Which statement about {topic} is correct?",
                question_type="single_choice",
                options=[
                    f"A correct statement about {topic}",
                    "An unrelated statement",
                    "A statement about another topic",
                ],
                correct_answer=f"A correct statement about {topic}",
                concept=topic,
                points=1.0,
            )
            for index in range(1, max(1, min(count, 20)) + 1)
        ]
        return GeneratedAssessment(
            title=f"Assessment: {topic}"[:200],
            instructions="Answer every question. You may review your answers before submitting.",
            questions=questions,
        )

    @staticmethod
    def _lesson_plan(context: dict[str, Any]) -> GeneratedLessonPlan:
        topic = str(context.get("topic", "the topic")).strip() or "the topic"
        objectives = list(context.get("objectives") or [])[:10]
        if not objectives:
            objectives = [f"Explain the main ideas of {topic}", f"Apply {topic} in practice"]
        duration = int(context.get("duration_minutes", 45))
        return GeneratedLessonPlan(
            title=f"Lesson plan: {topic}"[:200],
            summary=f"A {duration} minute lesson about {topic}.",
            objectives=objectives,
            activities=[
                GeneratedActivity(
                    name="Warm-up",
                    description=f"Ask students what they already know about {topic}.",
                    duration_minutes=max(1, duration // 6),
                ),
                GeneratedActivity(
                    name="Guided practice",
                    description=f"Work through two examples of {topic} together.",
                    duration_minutes=max(1, duration // 2),
                ),
                GeneratedActivity(
                    name="Independent practice",
                    description=f"Students apply {topic} to a short exercise.",
                    duration_minutes=max(1, duration // 3),
                ),
            ],
            assessment_ideas=[f"Exit ticket with one question about {topic}"],
        )

    @staticmethod
    def _gap_analysis(context: dict[str, Any]) -> GapAnalysis:
        concepts = [str(item) for item in context.get("concepts", []) if str(item).strip()][:5]
        if not concepts:
            concepts = ["general review"]
        return GapAnalysis(
            concepts_to_review=concepts,
            interventions=[
                SuggestedIntervention(
                    title=f"Practice: {concept}"[:200],
                    rationale=(
                        f"Repeated incorrect answers are evidence to review {concept}. "
                        "A teacher should confirm this before delivery."
                    ),
                    exercise=f"Three short practice questions about {concept}.",
                    concept=concept,
                )
                for concept in concepts[:3]
            ],
        )
