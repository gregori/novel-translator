"""One active translation job per novel chapter.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ACTIVE = "status IN ('queued', 'running', 'cancel_requested')"


def upgrade() -> None:
    """Reject a second active job for the same chapter at insert time."""
    op.create_index(
        "uq_translation_jobs_active_chapter",
        "translation_jobs",
        ["novel", "chapter"],
        unique=True,
        sqlite_where=sa.text(ACTIVE),
    )


def downgrade() -> None:
    """Drop the active-job uniqueness index."""
    op.drop_index(
        "uq_translation_jobs_active_chapter", table_name="translation_jobs"
    )
