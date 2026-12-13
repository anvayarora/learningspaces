"""Import all models so Alembic and metadata see them."""

from app.db.base import Base
from app.models.approval import ApprovalRequest
from app.models.assessment import Answer, Assessment, AssessmentAttempt, Question
from app.models.canvas import Canvas, CanvasEvent
from app.models.classroom import Classroom, ClassroomMember, ClassSession
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.lesson_plan import LessonPlan
from app.models.organisation import Organisation
from app.models.submission import Submission
from app.models.telemetry import Intervention, KnowledgeGap, LearningEvent
from app.models.user import User

__all__ = [
    "Answer",
    "ApprovalRequest",
    "Assessment",
    "AssessmentAttempt",
    "Base",
    "Canvas",
    "CanvasEvent",
    "ClassSession",
    "Classroom",
    "ClassroomMember",
    "Intervention",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "KnowledgeGap",
    "LearningEvent",
    "LessonPlan",
    "Organisation",
    "Question",
    "Submission",
    "User",
]
