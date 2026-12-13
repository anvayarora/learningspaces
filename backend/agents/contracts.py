"""Structured outputs shared by every AI provider.

Providers must return data that validates against these models. Free-form text is
never trusted or passed straight to a student.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class GeneratedQuestion(BaseModel):
    prompt: str = Field(min_length=5, max_length=500)
    question_type: Literal["single_choice", "multiple_choice", "short_answer"] = "single_choice"
    options: list[str] = Field(default_factory=list, max_length=6)
    correct_answer: str = Field(min_length=1, max_length=300)
    concept: str = Field(min_length=2, max_length=120)
    points: float = Field(default=1.0, gt=0, le=20)


class GeneratedAssessment(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    instructions: str = Field(default="", max_length=1000)
    questions: list[GeneratedQuestion] = Field(min_length=1, max_length=20)


class GeneratedActivity(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=1000)
    duration_minutes: int = Field(ge=1, le=180)


class GeneratedLessonPlan(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    summary: str = Field(default="", max_length=1000)
    objectives: list[str] = Field(default_factory=list, max_length=10)
    activities: list[GeneratedActivity] = Field(default_factory=list, max_length=10)
    assessment_ideas: list[str] = Field(default_factory=list, max_length=10)


class SuggestedIntervention(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    rationale: str = Field(min_length=5, max_length=1000)
    exercise: str = Field(min_length=5, max_length=2000)
    concept: str = Field(min_length=2, max_length=120)


class GapAnalysis(BaseModel):
    concepts_to_review: list[str] = Field(default_factory=list, max_length=5)
    interventions: list[SuggestedIntervention] = Field(default_factory=list, max_length=3)
