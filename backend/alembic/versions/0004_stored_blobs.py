"""Add stored_blobs table for PostgreSQL-backed object storage.

Revision ID: 0004_stored_blobs
Revises: 0003_user_preferences
Create Date: 2026-12-06 00:00:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_stored_blobs"
down_revision = "0003_user_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stored_blobs",
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("content_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("storage_key", name=op.f("pk_stored_blobs")),
    )


def downgrade() -> None:
    op.drop_table("stored_blobs")
