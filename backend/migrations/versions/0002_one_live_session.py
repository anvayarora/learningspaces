"""One live class session per classroom.

Revision ID: 0002_one_live_session
Revises: 0001_initial_schema
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_one_live_session"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostgreSQL partial unique index. It makes the "one live session" invariant
    # hold under concurrent transactions, not just in service code.
    op.execute(
        "CREATE UNIQUE INDEX uq_class_sessions_one_live "
        "ON class_sessions (classroom_id) "
        "WHERE status = 'live'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_class_sessions_one_live")
