"""Initial PostgreSQL schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "organisations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_organisations_slug", "organisations", ["slug"], unique=True)

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_users_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "role IN ('admin', 'teacher', 'student')", name="users_role_valid"
        ),
    )
    op.create_index("ix_users_organisation_id", "users", ["organisation_id"])
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "classrooms",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("subject", sa.String(120)),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("join_code", sa.String(12), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_classrooms_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"],
            name="fk_classrooms_created_by_id_users", ondelete="RESTRICT",
        ),
        sa.CheckConstraint("status IN ('active', 'archived')", name="classrooms_status_valid"),
    )
    op.create_index("ix_classrooms_organisation_id", "classrooms", ["organisation_id"])
    op.create_index("ix_classrooms_join_code", "classrooms", ["join_code"], unique=True)

    op.create_table(
        "classroom_members",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_classroom_members_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_classroom_members_user_id_users", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("classroom_id", "user_id", name="uq_classroom_members_classroom_user"),
        sa.CheckConstraint("role IN ('teacher', 'student')", name="classroom_members_role_valid"),
        sa.CheckConstraint(
            "status IN ('active', 'removed')", name="classroom_members_status_valid"
        ),
    )
    op.create_index("ix_classroom_members_classroom_id", "classroom_members", ["classroom_id"])
    op.create_index("ix_classroom_members_user_id", "classroom_members", ["user_id"])

    op.create_table(
        "class_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), server_default="scheduled", nullable=False),
        sa.Column("title", sa.String(200)),
        sa.Column("scheduled_start", sa.DateTime(timezone=True)),
        sa.Column("scheduled_end", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("livekit_room_name", sa.String(200), nullable=False),
        sa.Column("participant_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_class_sessions_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"],
            name="fk_class_sessions_created_by_id_users", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("livekit_room_name", name="uq_class_sessions_livekit_room_name"),
        sa.CheckConstraint(
            "status IN ('scheduled', 'live', 'ended', 'cancelled')",
            name="class_sessions_status_valid",
        ),
        sa.CheckConstraint(
            "scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end > scheduled_start",
            name="class_sessions_time_order",
        ),
    )
    op.create_index("ix_class_sessions_classroom_id", "class_sessions", ["classroom_id"])
    op.create_index("ix_class_sessions_status", "class_sessions", ["status"])

    op.create_table(
        "canvases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("class_session_id", sa.Uuid()),
        sa.Column("owner_id", sa.Uuid()),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), server_default="Canvas", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("is_locked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("snapshot", postgresql.JSONB()),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_canvases_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_canvases_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["class_session_id"], ["class_sessions.id"],
            name="fk_canvases_class_session_id_class_sessions", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"],
            name="fk_canvases_owner_id_users", ondelete="CASCADE",
        ),
        sa.CheckConstraint("type IN ('individual', 'shared')", name="canvases_type_valid"),
        sa.CheckConstraint(
            "(type = 'individual' AND owner_id IS NOT NULL)"
            " OR (type = 'shared' AND classroom_id IS NOT NULL)",
            name="canvases_owner_or_classroom",
        ),
    )
    op.create_index("ix_canvases_organisation_id", "canvases", ["organisation_id"])
    op.create_index("ix_canvases_classroom_id", "canvases", ["classroom_id"])
    op.create_index("ix_canvases_owner_id", "canvases", ["owner_id"])

    op.create_table(
        "canvas_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("canvas_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(20), nullable=False),
        sa.Column("client_event_id", sa.String(64)),
        sa.Column("payload", postgresql.JSONB()),
        sa.ForeignKeyConstraint(
            ["canvas_id"], ["canvases.id"],
            name="fk_canvas_events_canvas_id_canvases", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"],
            name="fk_canvas_events_actor_id_users", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("canvas_id", "seq", name="uq_canvas_events_canvas_seq"),
        sa.UniqueConstraint(
            "canvas_id", "client_event_id", name="uq_canvas_events_canvas_client_event"
        ),
        sa.CheckConstraint("seq > 0", name="canvas_events_seq_positive"),
        sa.CheckConstraint(
            "event_type IN ('stroke_start', 'stroke_move', 'stroke_end', 'clear', 'snapshot')",
            name="canvas_events_type_valid",
        ),
        sa.CheckConstraint(
            "(event_type <> 'stroke_move' AND event_type <> 'stroke_start') OR payload IS NOT NULL",
            name="canvas_events_payload_present",
        ),
    )
    op.create_index("ix_canvas_events_canvas_id", "canvas_events", ["canvas_id"])

    op.create_table(
        "submissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("class_session_id", sa.Uuid()),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(80)),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), server_default="uploaded", nullable=False),
        sa.Column("ocr_text", sa.Text()),
        sa.Column("ocr_provider", sa.String(40)),
        sa.Column("ocr_confidence", sa.Float()),
        sa.Column("ocr_error", sa.Text()),
        sa.Column("ocr_completed_at", sa.DateTime(timezone=True)),
        sa.Column("teacher_corrected_text", sa.Text()),
        sa.Column("teacher_verified_by_id", sa.Uuid()),
        sa.Column("teacher_verified_at", sa.DateTime(timezone=True)),
        sa.Column("teacher_verification_note", sa.Text()),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_submissions_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_submissions_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["class_session_id"], ["class_sessions.id"],
            name="fk_submissions_class_session_id_class_sessions", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"],
            name="fk_submissions_student_id_users", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["teacher_verified_by_id"], ["users.id"],
            name="fk_submissions_teacher_verified_by_id_users", ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "student_id", "idempotency_key", name="uq_submissions_student_idempotency"
        ),
        sa.CheckConstraint(
            "status IN ('uploaded', 'ocr_pending', 'ocr_complete', 'ocr_failed', 'verified')",
            name="submissions_status_valid",
        ),
        sa.CheckConstraint("size_bytes > 0", name="submissions_size_positive"),
    )
    op.create_index("ix_submissions_organisation_id", "submissions", ["organisation_id"])
    op.create_index("ix_submissions_classroom_id", "submissions", ["classroom_id"])
    op.create_index("ix_submissions_class_session_id", "submissions", ["class_session_id"])
    op.create_index("ix_submissions_student_id", "submissions", ["student_id"])
    op.create_index("ix_submissions_checksum_sha256", "submissions", ["checksum_sha256"])

    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("student_id", sa.Uuid()),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(20), server_default="processing", nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("char_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_knowledge_documents_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_knowledge_documents_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"],
            name="fk_knowledge_documents_student_id_users", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"],
            name="fk_knowledge_documents_created_by_id_users", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "scope IN ('student', 'classroom')", name="knowledge_documents_scope_valid"
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'indexed', 'failed')",
            name="knowledge_documents_status_valid",
        ),
        sa.CheckConstraint(
            "(scope = 'student' AND student_id IS NOT NULL)"
            " OR (scope = 'classroom' AND classroom_id IS NOT NULL)",
            name="knowledge_documents_scope_target",
        ),
    )
    op.create_index(
        "ix_knowledge_documents_organisation_id", "knowledge_documents", ["organisation_id"]
    )
    op.create_index(
        "ix_knowledge_documents_classroom_id", "knowledge_documents", ["classroom_id"]
    )
    op.create_index(
        "ix_knowledge_documents_student_id", "knowledge_documents", ["student_id"]
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), server_default="0", nullable=False),
        sa.Column("char_end", sa.Integer(), server_default="0", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["document_id"], ["knowledge_documents.id"],
            name="fk_knowledge_chunks_document_id_knowledge_documents", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunks_doc_index"),
        sa.CheckConstraint("chunk_index >= 0", name="knowledge_chunks_index_non_negative"),
    )
    op.create_index("ix_knowledge_chunks_document_id", "knowledge_chunks", ["document_id"])

    op.create_table(
        "lesson_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("objectives", postgresql.JSONB(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("source", sa.String(20), server_default="manual", nullable=False),
        sa.Column("ai_generated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("model", sa.String(120)),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("approved_version", sa.Integer()),
        sa.Column("approved_by_id", sa.Uuid()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_lesson_plans_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_lesson_plans_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"], ["users.id"],
            name="fk_lesson_plans_approved_by_id_users", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"],
            name="fk_lesson_plans_created_by_id_users", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'archived')", name="lesson_plans_status_valid"
        ),
        sa.CheckConstraint("source IN ('ai', 'manual')", name="lesson_plans_source_valid"),
        sa.CheckConstraint("version >= 1", name="lesson_plans_version_positive"),
    )
    op.create_index("ix_lesson_plans_organisation_id", "lesson_plans", ["organisation_id"])
    op.create_index("ix_lesson_plans_classroom_id", "lesson_plans", ["classroom_id"])

    op.create_table(
        "assessments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("class_session_id", sa.Uuid()),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("instructions", sa.Text()),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("source", sa.String(20), server_default="ai", nullable=False),
        sa.Column("ai_generated", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("model", sa.String(120)),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("approved_version", sa.Integer()),
        sa.Column("approved_by_id", sa.Uuid()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("distributed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_assessments_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_assessments_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["class_session_id"], ["class_sessions.id"],
            name="fk_assessments_class_session_id_class_sessions", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"], ["users.id"],
            name="fk_assessments_approved_by_id_users", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"],
            name="fk_assessments_created_by_id_users", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'distributed', 'closed')",
            name="assessments_status_valid",
        ),
        sa.CheckConstraint("source IN ('ai', 'manual')", name="assessments_source_valid"),
        sa.CheckConstraint("version >= 1", name="assessments_version_positive"),
    )
    op.create_index("ix_assessments_organisation_id", "assessments", ["organisation_id"])
    op.create_index("ix_assessments_classroom_id", "assessments", ["classroom_id"])

    op.create_table(
        "questions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("question_type", sa.String(30), nullable=False),
        sa.Column("options", postgresql.JSONB(), nullable=False),
        sa.Column("answer_key", postgresql.JSONB(), nullable=False),
        sa.Column("concept", sa.String(200)),
        sa.Column("points", sa.Float(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["assessments.id"],
            name="fk_questions_assessment_id_assessments", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("assessment_id", "order_index", name="uq_questions_assessment_order"),
        sa.CheckConstraint("order_index >= 0", name="questions_order_non_negative"),
        sa.CheckConstraint("points > 0", name="questions_points_positive"),
        sa.CheckConstraint(
            "question_type IN ('single_choice', 'multiple_choice', 'short_answer')",
            name="questions_type_valid",
        ),
    )
    op.create_index("ix_questions_assessment_id", "questions", ["assessment_id"])

    op.create_table(
        "assessment_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), server_default="in_progress", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("score", sa.Float()),
        sa.Column("max_score", sa.Float()),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["assessments.id"],
            name="fk_assessment_attempts_assessment_id_assessments", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"],
            name="fk_assessment_attempts_student_id_users", ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "assessment_id", "student_id", name="uq_assessment_attempts_assessment_student"
        ),
        sa.CheckConstraint(
            "status IN ('in_progress', 'submitted', 'graded')",
            name="assessment_attempts_status_valid",
        ),
    )
    op.create_index(
        "ix_assessment_attempts_assessment_id", "assessment_attempts", ["assessment_id"]
    )
    op.create_index("ix_assessment_attempts_student_id", "assessment_attempts", ["student_id"])

    op.create_table(
        "answers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=False),
        sa.Column("is_correct", sa.Boolean()),
        sa.Column("awarded_points", sa.Float()),
        sa.Column("feedback", sa.Text()),
        sa.Column(
            "ai_generated_evaluation", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("teacher_corrected", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("teacher_corrected_by_id", sa.Uuid()),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["assessment_attempts.id"],
            name="fk_answers_attempt_id_assessment_attempts", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"], ["questions.id"],
            name="fk_answers_question_id_questions", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["teacher_corrected_by_id"], ["users.id"],
            name="fk_answers_teacher_corrected_by_id_users", ondelete="SET NULL",
        ),
        sa.UniqueConstraint("attempt_id", "question_id", name="uq_answers_attempt_question"),
    )
    op.create_index("ix_answers_attempt_id", "answers", ["attempt_id"])
    op.create_index("ix_answers_question_id", "answers", ["question_id"])

    op.create_table(
        "learning_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("class_session_id", sa.Uuid()),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("source", sa.String(20), server_default="system", nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("correlation_id", sa.String(80)),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_learning_events_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_learning_events_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["class_session_id"], ["class_sessions.id"],
            name="fk_learning_events_class_session_id_class_sessions", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"],
            name="fk_learning_events_actor_id_users", ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "source IN ('student', 'teacher', 'system', 'ai')",
            name="learning_events_source_valid",
        ),
    )
    op.create_index("ix_learning_events_organisation_id", "learning_events", ["organisation_id"])
    op.create_index("ix_learning_events_classroom_id", "learning_events", ["classroom_id"])
    op.create_index(
        "ix_learning_events_class_session_id", "learning_events", ["class_session_id"]
    )
    op.create_index("ix_learning_events_actor_id", "learning_events", ["actor_id"])
    op.create_index("ix_learning_events_event_type", "learning_events", ["event_type"])
    op.create_index("ix_learning_events_correlation_id", "learning_events", ["correlation_id"])
    op.create_index("ix_learning_events_occurred_at", "learning_events", ["occurred_at"])

    op.create_table(
        "knowledge_gaps",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("concept", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), server_default="suspected", nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("ai_generated", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("evidence_attempt_id", sa.Uuid()),
        sa.Column("reviewed_by_id", sa.Uuid()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_knowledge_gaps_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_knowledge_gaps_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"],
            name="fk_knowledge_gaps_student_id_users", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_attempt_id"], ["assessment_attempts.id"],
            name="fk_knowledge_gaps_evidence_attempt_id_assessment_attempts", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_id"], ["users.id"],
            name="fk_knowledge_gaps_reviewed_by_id_users", ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('suspected', 'confirmed', 'dismissed')",
            name="knowledge_gaps_status_valid",
        ),
    )
    op.create_index("ix_knowledge_gaps_organisation_id", "knowledge_gaps", ["organisation_id"])
    op.create_index("ix_knowledge_gaps_classroom_id", "knowledge_gaps", ["classroom_id"])
    op.create_index("ix_knowledge_gaps_student_id", "knowledge_gaps", ["student_id"])

    op.create_table(
        "interventions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_gap_id", sa.Uuid()),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), server_default="proposed", nullable=False),
        sa.Column("proposed_by_agent", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("model", sa.String(120)),
        sa.Column("approved_by_id", sa.Uuid()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text()),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_interventions_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_interventions_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["users.id"],
            name="fk_interventions_student_id_users", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_gap_id"], ["knowledge_gaps.id"],
            name="fk_interventions_knowledge_gap_id_knowledge_gaps", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"], ["users.id"],
            name="fk_interventions_approved_by_id_users", ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'approved', 'rejected', 'delivered')",
            name="interventions_status_valid",
        ),
    )
    op.create_index("ix_interventions_organisation_id", "interventions", ["organisation_id"])
    op.create_index("ix_interventions_classroom_id", "interventions", ["classroom_id"])
    op.create_index("ix_interventions_student_id", "interventions", ["student_id"])

    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("target_type", sa.String(30), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("target_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("requested_by_id", sa.Uuid()),
        sa.Column("decided_by_id", sa.Uuid()),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text()),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organisation_id"], ["organisations.id"],
            name="fk_approval_requests_organisation_id_organisations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["classroom_id"], ["classrooms.id"],
            name="fk_approval_requests_classroom_id_classrooms", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"], ["users.id"],
            name="fk_approval_requests_requested_by_id_users", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_id"], ["users.id"],
            name="fk_approval_requests_decided_by_id_users", ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="approval_requests_status_valid",
        ),
        sa.CheckConstraint(
            "target_type IN ('assessment', 'intervention', 'lesson_plan')",
            name="approval_requests_target_valid",
        ),
    )
    op.create_index(
        "ix_approval_requests_organisation_id", "approval_requests", ["organisation_id"]
    )
    op.create_index("ix_approval_requests_classroom_id", "approval_requests", ["classroom_id"])
    op.create_index("ix_approval_requests_target_id", "approval_requests", ["target_id"])
    op.create_index("ix_approval_requests_status", "approval_requests", ["status"])


def downgrade() -> None:
    for table in (
        "approval_requests",
        "interventions",
        "knowledge_gaps",
        "learning_events",
        "answers",
        "assessment_attempts",
        "questions",
        "assessments",
        "lesson_plans",
        "knowledge_chunks",
        "knowledge_documents",
        "submissions",
        "canvas_events",
        "canvases",
        "class_sessions",
        "classroom_members",
        "classrooms",
        "users",
        "organisations",
    ):
        op.drop_table(table)
