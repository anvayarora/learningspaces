"""Assessment schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ORMModel

QuestionType = str


class QuestionRead(ORMModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    order_index: int
    prompt: str
    question_type: str
    options: list
    points: float
    concept: str | None


class AssessmentRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID
    class_session_id: uuid.UUID | None
    title: str
    instructions: str | None
    status: str
    source: str
    ai_generated: bool
    model: str | None
    version: int
    approved_version: int | None
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    distributed_at: datetime | None
    created_by_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    questions: list[QuestionRead] = Field(default_factory=list)


class AssessmentGenerate(BaseModel):
    classroom_id: uuid.UUID
    topic: str = Field(min_length=3, max_length=300)
    question_count: int = Field(default=5, ge=1, le=20)
    source_document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    class_session_id: uuid.UUID | None = None


class AssessmentUpdateQuestion(BaseModel):
    id: uuid.UUID | None = None
    prompt: str = Field(min_length=3, max_length=2000)
    question_type: QuestionType = "single_choice"
    options: list[str] = Field(default_factory=list, max_length=10)
    correct_answer: str = Field(min_length=1, max_length=1000)
    concept: str | None = Field(default=None, max_length=200)
    points: float = Field(default=1.0, gt=0, le=100)


class AssessmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    instructions: str | None = Field(default=None, max_length=2000)
    questions: list[AssessmentUpdateQuestion] | None = None


class AnswerSubmit(BaseModel):
    question_id: uuid.UUID
    response: str = Field(max_length=4000)


class AttemptSubmit(BaseModel):
    answers: list[AnswerSubmit] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _unique_questions(self):
        ids = [answer.question_id for answer in self.answers]
        if len(ids) != len(set(ids)):
            raise ValueError("Each question may be answered once per submission.")
        return self


class AnswerRead(ORMModel):
    id: uuid.UUID
    attempt_id: uuid.UUID
    question_id: uuid.UUID
    response: dict
    is_correct: bool | None
    awarded_points: float | None
    feedback: str | None
    ai_generated_evaluation: bool
    teacher_corrected: bool


class AttemptRead(ORMModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    status: str
    started_at: datetime | None
    submitted_at: datetime | None
    score: float | None
    max_score: float | None
    created_at: datetime
    updated_at: datetime


class AttemptResult(BaseModel):
    attempt: AttemptRead
    answers: list[AnswerRead]
    gaps: list[dict]
    interventions: list[dict]


class AnswerCorrection(BaseModel):
    is_correct: bool
    awarded_points: float | None = Field(default=None, ge=0)
    feedback: str | None = Field(default=None, max_length=4000)
