"""Add additive department_id and content_hash metadata columns on document_chunks.

Revision ID: 0002_rag_chunk_hash_and_dept
Revises: 0001_initial_enterprise
Create Date: 2026-12-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_rag_chunk_hash_and_dept"
down_revision = "0001_initial_enterprise"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column("department_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "document_chunks",
        sa.Column("content_hash", sa.String(length=64), nullable=True),
    )
    dialect = op.get_bind().dialect.name
    if dialect != "sqlite":
        op.create_foreign_key(
            "fk_document_chunks_department_id_departments",
            "document_chunks",
            "departments",
            ["department_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_chunks_org_content_hash", "document_chunks", ["org_id", "content_hash"])


def downgrade() -> None:
    op.drop_index("ix_chunks_org_content_hash", table_name="document_chunks")
    dialect = op.get_bind().dialect.name
    if dialect != "sqlite":
        op.drop_constraint(
            "fk_document_chunks_department_id_departments",
            "document_chunks",
            type_="foreignkey",
        )
    op.drop_column("document_chunks", "content_hash")
    op.drop_column("document_chunks", "department_id")
