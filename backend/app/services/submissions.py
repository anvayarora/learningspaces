"""Notebook upload, OCR and teacher verification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied
from app.models.enums import EventSource, SubmissionStatus, UserRole
from app.models.submission import Submission
from app.models.user import User
from app.schemas.submission import OcrResult
from app.services.access import ClassroomAccess, resolve_classroom_access
from app.services.ocr import OcrProvider
from app.services.storage import ALLOWED_UPLOAD_TYPES, StorageProvider
from app.services.telemetry import TelemetryService


class SubmissionService:
    async def create(
        self,
        session: AsyncSession,
        *,
        storage: StorageProvider,
        user: User,
        access: ClassroomAccess,
        upload,
        idempotency_key: str | None,
        class_session_id: uuid.UUID | None,
        max_upload_size: int,
    ) -> Submission:
        if user.role != UserRole.STUDENT:
            raise PermissionDenied("Only students can submit notebook work.")

        if idempotency_key:
            existing = (
                await session.execute(
                    select(Submission).where(
                        Submission.student_id == user.id,
                        Submission.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                # Retried upload after a failed response: do not store a copy.
                return existing

        stored = await storage.save_stream(
            upload,
            category="uploads",
            original_filename=upload.filename or "upload",
            content_type=upload.content_type or "application/octet-stream",
            max_bytes=max_upload_size,
            allowed_types=ALLOWED_UPLOAD_TYPES,
        )

        submission = Submission(
            organisation_id=user.organisation_id,
            classroom_id=access.classroom.id,
            class_session_id=class_session_id,
            student_id=user.id,
            idempotency_key=idempotency_key,
            original_filename=stored.original_filename,
            storage_key=stored.key,
            content_type=stored.content_type,
            size_bytes=stored.size,
            checksum_sha256=stored.sha256,
            status=SubmissionStatus.UPLOADED,
        )
        session.add(submission)
        await session.flush()
        TelemetryService.record(
            session,
            organisation_id=user.organisation_id,
            event_type="submission.uploaded",
            actor=user,
            classroom_id=access.classroom.id,
            class_session_id=class_session_id,
            source=EventSource.STUDENT,
            payload={"submission_id": str(submission.id), "size_bytes": stored.size},
        )
        await session.commit()
        await session.refresh(submission)
        return submission

    async def get_for_classroom(
        self,
        session: AsyncSession,
        *,
        user: User,
        classroom_id: uuid.UUID,
        submission_id: uuid.UUID,
    ) -> Submission:
        access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
        submission = await session.get(Submission, submission_id)
        if submission is None or submission.classroom_id != classroom_id:
            raise NotFound("Submission was not found.")
        if submission.organisation_id != user.organisation_id:
            raise NotFound("Submission was not found.")
        if access.is_student and submission.student_id != user.id:
            raise PermissionDenied("This submission belongs to another student.")
        return submission

    async def run_ocr(
        self,
        session: AsyncSession,
        *,
        submission: Submission,
        provider: OcrProvider,
        storage: StorageProvider,
    ) -> OcrResult:
        if submission.status in (SubmissionStatus.VERIFIED, SubmissionStatus.OCR_COMPLETE):
            # Idempotent: return the stored derived text.
            return OcrResult(
                submission_id=submission.id,
                status=submission.status,
                text=submission.ocr_text,
                provider=submission.ocr_provider,
                confidence=submission.ocr_confidence,
                error=submission.ocr_error,
            )

        from app.services.ocr import OcrOutput  # local import keeps module surface small

        try:
            output: OcrOutput = await provider.extract(
                storage.absolute_path(submission.storage_key), submission.content_type
            )
        except Exception as exc:
            submission.status = SubmissionStatus.OCR_FAILED
            submission.ocr_error = "OCR extraction failed."
            submission.ocr_provider = provider.name
            await session.commit()
            raise exc

        submission.ocr_text = output.text
        submission.ocr_provider = output.provider
        submission.ocr_confidence = output.confidence
        submission.ocr_completed_at = datetime.now(UTC)
        submission.ocr_error = None
        submission.status = SubmissionStatus.OCR_COMPLETE
        await session.commit()
        await session.refresh(submission)
        return OcrResult(
            submission_id=submission.id,
            status=submission.status,
            text=submission.ocr_text,
            provider=submission.ocr_provider,
            confidence=submission.ocr_confidence,
            error=None,
        )

    async def verify(
        self,
        session: AsyncSession,
        *,
        submission: Submission,
        teacher: User,
        note: str | None,
        corrected_text: str | None,
    ) -> Submission:
        if submission.organisation_id != teacher.organisation_id:
            raise NotFound("Submission was not found.")
        if submission.status in (SubmissionStatus.OCR_PENDING,):
            raise Conflict("OCR is still running for this submission.")
        submission.status = SubmissionStatus.VERIFIED
        submission.teacher_verified_by_id = teacher.id
        submission.teacher_verified_at = datetime.now(UTC)
        submission.teacher_verification_note = note
        if corrected_text is not None:
            submission.teacher_corrected_text = corrected_text
        await session.commit()
        await session.refresh(submission)
        return submission
