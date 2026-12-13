"""String enumerations stored in PostgreSQL columns with check constraints."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    TEACHER = "teacher"
    STUDENT = "student"


class ClassroomStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class MemberRole(StrEnum):
    TEACHER = "teacher"
    STUDENT = "student"


class MemberStatus(StrEnum):
    ACTIVE = "active"
    REMOVED = "removed"


class SessionStatus(StrEnum):
    SCHEDULED = "scheduled"
    LIVE = "live"
    ENDED = "ended"
    CANCELLED = "cancelled"


class MediaCleanupStatus(StrEnum):
    """State of the LiveKit room cleanup for an ended session."""

    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"


class CanvasType(StrEnum):
    INDIVIDUAL = "individual"
    SHARED = "shared"


class CanvasEventType(StrEnum):
    STROKE_START = "stroke_start"
    STROKE_MOVE = "stroke_move"
    STROKE_END = "stroke_end"
    CLEAR = "clear"
    SNAPSHOT = "snapshot"


class SubmissionStatus(StrEnum):
    UPLOADED = "uploaded"
    OCR_PENDING = "ocr_pending"
    OCR_COMPLETE = "ocr_complete"
    OCR_FAILED = "ocr_failed"
    VERIFIED = "verified"


class KnowledgeScope(StrEnum):
    STUDENT = "student"
    CLASSROOM = "classroom"


class DocumentStatus(StrEnum):
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class LessonPlanStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    ARCHIVED = "archived"


class AssessmentStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    DISTRIBUTED = "distributed"
    CLOSED = "closed"


class AttemptStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    GRADED = "graded"


class GapStatus(StrEnum):
    SUSPECTED = "suspected"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class InterventionStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    DELIVERED = "delivered"


class EventSource(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"
    SYSTEM = "system"
    AI = "ai"


class AssessmentSource(StrEnum):
    AI = "ai"
    MANUAL = "manual"


class ApprovalType(StrEnum):
    ASSESSMENT = "assessment"
    INTERVENTION = "intervention"
    LESSON_PLAN = "lesson_plan"
