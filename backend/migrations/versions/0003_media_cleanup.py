"""Persist LiveKit room cleanup state and issued token identities.

Revision ID: 0003_media_cleanup
Revises: 0002_one_live_session
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_media_cleanup"
down_revision: str | None = "0002_one_live_session"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "class_sessions",
        sa.Column(
            "media_cleanup_status",
            sa.String(length=20),
            nullable=False,
            server_default="not_required",
        ),
    )
    op.add_column(
        "class_sessions",
        sa.Column(
            "media_cleanup_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "class_sessions",
        sa.Column("media_cleanup_updated_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "class_sessions",
        sa.Column(
            "media_issued_identities",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.create_check_constraint(
        "media_cleanup_status_valid",
        "class_sessions",
        "media_cleanup_status IN ('not_required', 'pending', 'complete', 'failed')",
    )
    op.create_index(
        "ix_class_sessions_media_cleanup_status",
        "class_sessions",
        ["media_cleanup_status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_class_sessions_media_cleanup_status", table_name="class_sessions"
    )
    op.drop_constraint(
        "media_cleanup_status_valid",
        "class_sessions",
        type_="check",
    )
    op.drop_column("class_sessions", "media_issued_identities")
    op.drop_column("class_sessions", "media_cleanup_updated_at")
    op.drop_column("class_sessions", "media_cleanup_attempts")
    op.drop_column("class_sessions", "media_cleanup_status")
