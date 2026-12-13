"""Interactive assessments: generation, approval, attempts and evaluation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from agents.base import AgentError, LLMProvider
from agents.contracts import GeneratedAssessment
from agents.domains import AssessmentAgent, GapAnalysisAgent
from app.core.errors import Conflict, NotFound
from app.models.approval import ApprovalRequest
from app.models.assessment import Answer, Assessment, AssessmentAttempt, Question
from app.models.enums import (
    ApprovalStatus,
    ApprovalType,
    AssessmentSource,
    AssessmentStatus,
    AttemptStatus,
    EventSource,
    GapStatus,
    InterventionStatus,
)
from app.models.telemetry import Intervention, KnowledgeGap
from app.models.user import User
from app.schemas.assessment import (
    AnswerCorrection,
    AnswerRead,
    AssessmentUpdate,
    AttemptRead,
    AttemptResult,
    AttemptSubmit,
    QuestionRead,
)
from app.services.access import ClassroomAccess
from app.services.ai_errors import map_agent_error
from app.services.approvals import ApprovalService
from app.services.telemetry import TelemetryService


def _normalise(value: str) -> str:
    return " ".join(value.strip().lower().split())


class AssessmentService:
    async def load(
        self, session: AsyncSession, *, assessment_id: uuid.UUID, organisation_id: uuid.UUID
    ) -> Assessment:
        assessment = (
            await session.execute(
                select(Assessment)
                .options(selectinload(Assessment.questions))
                .where(Assessment.id == assessment_id)
            )
        ).scalar_one_or_none()
        if assessment is None or assessment.organisation_id != organisation_id:
            raise NotFound("Assessment was not found.")
        return assessment

    async def generate(
        self,
        session: AsyncSession,
        *,
        provider: LLMProvider,
        actor: User,
        access: ClassroomAccess,
        topic: str,
        question_count: int,
        excerpts: list[str],
        class_session_id: uuid.UUID | None,
    ) -> Assessment:
        agent = AssessmentAgent(provider)
        try:
            result: GeneratedAssessment = await agent.generate(
                topic=topic, question_count=question_count, excerpts=excerpts
            )
        except AgentError as exc:
            raise map_agent_error(exc) from exc

        assessment = Assessment(
            organisation_id=actor.organisation_id,
            classroom_id=access.classroom.id,
            class_session_id=class_session_id,
            title=result.title,
            instructions=result.instructions or None,
            status=AssessmentStatus.DRAFT,
            source=AssessmentSource.AI,
            ai_generated=True,
            model=provider.model,
            created_by_id=actor.id,
        )
        session.add(assessment)
        await session.flush()

        for index, question in enumerate(result.questions):
            session.add(
                Question(
                    assessment_id=assessment.id,
                    order_index=index,
                    prompt=question.prompt,
                    question_type=question.question_type,
                    options=question.options,
                    answer_key={"answer": question.correct_answer},
                    concept=question.concept,
                    points=question.points,
                )
            )
        await ApprovalService().create(
            session,
            organisation_id=actor.organisation_id,
            classroom_id=access.classroom.id,
            target_type=ApprovalType.ASSESSMENT,
            target_id=assessment.id,
            target_version=assessment.version,
            title=f"Approve assessment: {assessment.title}"[:255],
            requested_by=actor,
        )
        await session.commit()
        return await self.load(
            session, assessment_id=assessment.id, organisation_id=actor.organisation_id
        )

    async def update(
        self, session: AsyncSession, *, assessment: Assessment, payload: AssessmentUpdate
    ) -> Assessment:
        if assessment.status == AssessmentStatus.DISTRIBUTED and payload.questions is not None:
            raise Conflict("Distributed assessments cannot be edited. Close it first.")

        changed = False
        if payload.title is not None and payload.title != assessment.title:
            assessment.title = payload.title
            changed = True
        if payload.instructions is not None and payload.instructions != assessment.instructions:
            assessment.instructions = payload.instructions
            changed = True

        if payload.questions is not None:
            existing = {question.id: question for question in assessment.questions}
            keep_ids = set()
            for index, item in enumerate(payload.questions):
                payload_key = {"answer": item.correct_answer}
                if item.id is not None and item.id in existing:
                    question = existing[item.id]
                    keep_ids.add(question.id)
                else:
                    question = Question(assessment_id=assessment.id, order_index=index)
                    session.add(question)
                question.prompt = item.prompt
                question.question_type = item.question_type
                question.options = item.options
                question.answer_key = payload_key
                question.concept = item.concept
                question.points = item.points
                question.order_index = index
            for question_id, question in existing.items():
                if question_id not in keep_ids:
                    await session.delete(question)
            changed = True

        if changed:
            assessment.version += 1
            assessment.status = AssessmentStatus.DRAFT
            assessment.approved_version = None
            assessment.approved_by_id = None
            assessment.approved_at = None
            await ApprovalService().create(
                session,
                organisation_id=assessment.organisation_id,
                classroom_id=assessment.classroom_id,
                target_type=ApprovalType.ASSESSMENT,
                target_id=assessment.id,
                target_version=assessment.version,
                title=f"Approve assessment: {assessment.title}"[:255],
            )
        await session.commit()
        return await self.load(
            session,
            assessment_id=assessment.id,
            organisation_id=assessment.organisation_id,
        )

    async def approve(
        self,
        session: AsyncSession,
        *,
        assessment: Assessment,
        teacher: User,
        note: str | None,
    ) -> Assessment:
        if assessment.status == AssessmentStatus.DRAFT:
            assessment.status = AssessmentStatus.APPROVED
            assessment.approved_version = assessment.version
            assessment.approved_by_id = teacher.id
            assessment.approved_at = datetime.now(UTC)
            pending = (
                await session.execute(
                    select(ApprovalRequest).where(
                        ApprovalRequest.target_type == ApprovalType.ASSESSMENT,
                        ApprovalRequest.target_id == assessment.id,
                        ApprovalRequest.target_version == assessment.version,
                        ApprovalRequest.status == ApprovalStatus.PENDING,
                    )
                )
            ).scalar_one_or_none()
            if pending is not None:
                await ApprovalService().decide(
                    session, approval=pending, actor=teacher, approve=True, note=note
                )
            await session.commit()
        elif assessment.status == AssessmentStatus.APPROVED:
            return assessment
        else:
            raise Conflict("Only a draft assessment can be approved.")
        return await self.load(
            session,
            assessment_id=assessment.id,
            organisation_id=assessment.organisation_id,
        )

    async def distribute(
        self, session: AsyncSession, *, assessment: Assessment, teacher: User
    ) -> Assessment:
        if assessment.status == AssessmentStatus.DISTRIBUTED:
            return assessment
        if assessment.status != AssessmentStatus.APPROVED:
            raise Conflict("Only an approved assessment can be distributed.")
        if assessment.approved_version != assessment.version:
            raise Conflict("Assessment content changed after approval. Approve it again.")
        assessment.status = AssessmentStatus.DISTRIBUTED
        assessment.distributed_at = datetime.now(UTC)
        TelemetryService.record(
            session,
            organisation_id=assessment.organisation_id,
            event_type="assessment.distributed",
            actor=teacher,
            classroom_id=assessment.classroom_id,
            source=EventSource.TEACHER,
            payload={"assessment_id": str(assessment.id)},
        )
        await session.commit()
        return await self.load(
            session,
            assessment_id=assessment.id,
            organisation_id=assessment.organisation_id,
        )

    async def start_attempt(
        self, session: AsyncSession, *, assessment: Assessment, student: User
    ) -> AssessmentAttempt:
        if assessment.status not in (AssessmentStatus.DISTRIBUTED, AssessmentStatus.CLOSED):
            raise Conflict("This assessment is not open for attempts.")
        existing = (
            await session.execute(
                select(AssessmentAttempt).where(
                    AssessmentAttempt.assessment_id == assessment.id,
                    AssessmentAttempt.student_id == student.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            # Reconnect or repeated press: return the same attempt.
            return existing

        attempt = AssessmentAttempt(
            assessment_id=assessment.id,
            student_id=student.id,
            status=AttemptStatus.IN_PROGRESS,
            started_at=datetime.now(UTC),
        )
        session.add(attempt)
        TelemetryService.record(
            session,
            organisation_id=assessment.organisation_id,
            event_type="assessment.attempt_started",
            actor=student,
            classroom_id=assessment.classroom_id,
            source=EventSource.STUDENT,
            payload={"assessment_id": str(assessment.id)},
        )
        try:
            await session.commit()
        except IntegrityError:
            # A concurrent request won the unique (assessment, student) insert.
            await session.rollback()
            existing = (
                await session.execute(
                    select(AssessmentAttempt).where(
                        AssessmentAttempt.assessment_id == assessment.id,
                        AssessmentAttempt.student_id == student.id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            raise
        await session.refresh(attempt)
        return attempt

    async def submit_attempt(
        self,
        session: AsyncSession,
        *,
        provider: LLMProvider,
        attempt: AssessmentAttempt,
        student: User,
        payload: AttemptSubmit,
    ) -> AttemptResult:
        # Lock the attempt so two concurrent submits cannot both write answers.
        locked = await session.get(AssessmentAttempt, attempt.id, with_for_update=True)
        if locked is not None:
            await session.refresh(attempt)
        assessment = await self.load(
            session,
            assessment_id=attempt.assessment_id,
            organisation_id=student.organisation_id,
        )
        if attempt.status != AttemptStatus.IN_PROGRESS:
            return await self._result(session, attempt=attempt)

        questions = {question.id: question for question in assessment.questions}
        for item in payload.answers:
            if item.question_id not in questions:
                raise Conflict("An answer refers to a question from another assessment.")

        max_score = sum(question.points for question in questions.values())
        score = 0.0
        wrong_concepts: list[str] = []
        wrong_evidence: list[dict] = []

        for item in payload.answers:
            question = questions[item.question_id]
            expected = str(question.answer_key.get("answer", ""))
            is_correct = _normalise(item.response) == _normalise(expected)
            awarded = question.points if is_correct else 0.0
            score += awarded
            session.add(
                Answer(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    response={"answer": item.response},
                    is_correct=is_correct,
                    awarded_points=awarded,
                    ai_generated_evaluation=True,
                )
            )
            if not is_correct:
                concept = question.concept or "general"
                wrong_concepts.append(concept)
                wrong_evidence.append(
                    {
                        "question_id": str(question.id),
                        "concept": concept,
                        "answered": item.response,
                    }
                )

        attempt.status = AttemptStatus.SUBMITTED
        attempt.submitted_at = datetime.now(UTC)
        attempt.score = score
        attempt.max_score = max_score

        gaps: list[KnowledgeGap] = []
        interventions: list[Intervention] = []
        if wrong_concepts:
            try:
                analysis = await GapAnalysisAgent(provider).analyse(
                    concepts=sorted(set(wrong_concepts)), wrong_answers=wrong_evidence
                )
            except AgentError:
                analysis = None

            if analysis is not None:
                for concept in analysis.concepts_to_review:
                    gap = KnowledgeGap(
                        organisation_id=assessment.organisation_id,
                        classroom_id=assessment.classroom_id,
                        student_id=student.id,
                        concept=concept[:200],
                        status=GapStatus.SUSPECTED,
                        summary="AI-suggested gap from incorrect answers. Teacher review required.",
                        evidence=wrong_evidence,
                        ai_generated=True,
                        evidence_attempt_id=attempt.id,
                    )
                    session.add(gap)
                    gaps.append(gap)
                await session.flush()

                for suggestion in analysis.interventions:
                    gap_id = gaps[0].id if gaps else None
                    intervention = Intervention(
                        organisation_id=assessment.organisation_id,
                        classroom_id=assessment.classroom_id,
                        student_id=student.id,
                        knowledge_gap_id=gap_id,
                        title=suggestion.title,
                        content={
                            "rationale": suggestion.rationale,
                            "exercise": suggestion.exercise,
                            "concept": suggestion.concept,
                        },
                        status=InterventionStatus.PROPOSED,
                        proposed_by_agent=True,
                        model=provider.model,
                    )
                    session.add(intervention)
                    await session.flush()
                    interventions.append(intervention)
                    await ApprovalService().create(
                        session,
                        organisation_id=assessment.organisation_id,
                        classroom_id=assessment.classroom_id,
                        target_type=ApprovalType.INTERVENTION,
                        target_id=intervention.id,
                        target_version=1,
                        title=f"Approve intervention: {intervention.title}"[:255],
                        payload={"student_id": str(student.id)},
                    )

        TelemetryService.record(
            session,
            organisation_id=assessment.organisation_id,
            event_type="assessment.submitted",
            actor=student,
            classroom_id=assessment.classroom_id,
            source=EventSource.STUDENT,
            payload={
                "assessment_id": str(assessment.id),
                "attempt_id": str(attempt.id),
                "score": score,
                "max_score": max_score,
            },
        )
        TelemetryService.record(
            session,
            organisation_id=assessment.organisation_id,
            event_type="knowledge_gap.suspected",
            actor=student,
            classroom_id=assessment.classroom_id,
            source=EventSource.AI,
            payload={"concepts": sorted(set(wrong_concepts))},
        )
        await session.commit()
        return await self._result(session, attempt=attempt)

    async def correct_answer(
        self,
        session: AsyncSession,
        *,
        answer: Answer,
        teacher: User,
        correction: AnswerCorrection,
    ) -> Answer:
        if answer.ai_generated_evaluation and not answer.teacher_corrected:
            pass  # first manual correction is expected
        answer.is_correct = correction.is_correct
        answer.awarded_points = correction.awarded_points
        answer.feedback = correction.feedback
        answer.teacher_corrected = True
        answer.teacher_corrected_by_id = teacher.id
        await session.flush()

        # A teacher correction changes the attempt total. Recalculate it from
        # the stored answers so the result stays consistent with the answers.
        attempt = await session.get(AssessmentAttempt, answer.attempt_id)
        if attempt is not None:
            total = (
                await session.execute(
                    select(func.coalesce(func.sum(Answer.awarded_points), 0.0)).where(
                        Answer.attempt_id == attempt.id
                    )
                )
            ).scalar_one()
            attempt.score = float(total)
        await session.commit()
        await session.refresh(answer)
        return answer

    async def _result(self, session: AsyncSession, *, attempt: AssessmentAttempt) -> AttemptResult:
        # SQL-expression onupdate expires updated_at after a flush. Refresh it
        # asynchronously before Pydantic reads ORM attributes.
        await session.refresh(attempt)
        answers = list(
            (await session.execute(select(Answer).where(Answer.attempt_id == attempt.id)))
            .scalars()
            .all()
        )
        gaps = list(
            (
                await session.execute(
                    select(KnowledgeGap).where(KnowledgeGap.evidence_attempt_id == attempt.id)
                )
            )
            .scalars()
            .all()
        )
        interventions = list(
            (
                await session.execute(
                    select(Intervention).where(Intervention.student_id == attempt.student_id)
                )
            )
            .scalars()
            .all()
        )
        return AttemptResult(
            attempt=AttemptRead.model_validate(attempt),
            answers=[AnswerRead.model_validate(answer) for answer in answers],
            gaps=[
                {
                    "id": str(gap.id),
                    "concept": gap.concept,
                    "status": gap.status,
                    "ai_generated": gap.ai_generated,
                }
                for gap in gaps
            ],
            interventions=[
                {
                    "id": str(item.id),
                    "title": item.title,
                    "status": item.status,
                    "requires_teacher_approval": True,
                }
                for item in interventions
            ],
        )


def question_read(question: Question) -> QuestionRead:
    return QuestionRead.model_validate(question)
