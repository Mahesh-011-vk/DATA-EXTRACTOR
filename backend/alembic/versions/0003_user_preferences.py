"""Add user preferences JSON column for persistent UX and onboarding state.

Revision ID: 0003_user_preferences
Revises: 0002_rag_chunk_hash_and_dept
Create Date: 2026-12-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_user_preferences"
down_revision = "0002_rag_chunk_hash_and_dept"
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "preferences_json",
            _json_type(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "preferences_json")
