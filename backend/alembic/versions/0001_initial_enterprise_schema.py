"""Initial enterprise schema with RBAC, documents, versions, ingestion, chunks, vectors, and audit logs.

Revision ID: 0001_initial_enterprise
Revises:
Create Date: 2026-11-30
"""
from __future__ import annotations

import uuid

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0001_initial_enterprise"
down_revision = None
branch_labels = None
depends_on = None


def _uuid_type() -> sa.Uuid:
    return sa.Uuid(as_uuid=True)


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _tsvector_type() -> sa.Text:
    return sa.Text().with_variant(postgresql.TSVECTOR(), "postgresql")


def _vector_type() -> sa.Text:
    return sa.Text().with_variant(Vector(1024), "postgresql")


def _uuid_list_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.ARRAY(postgresql.UUID(as_uuid=True)), "postgresql")


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "organizations",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False, unique=True),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="365"),
        sa.Column("settings_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "roles",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("name", sa.String(length=64), nullable=False, unique=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("permissions_json", _json_type(), nullable=False),
    )

    op.create_table(
        "departments",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("org_id", "code", name="uq_departments_org_code"),
    )
    op.create_index("ix_departments_org_id", "departments", ["org_id"])

    op.create_table(
        "groups",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", _uuid_type(), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("org_id", "name", name="uq_groups_org_name"),
    )
    op.create_index("ix_groups_org_id", "groups", ["org_id"])

    op.create_table(
        "users",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", _uuid_type(), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("role_id", _uuid_type(), sa.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False, unique=True),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("oidc_subject", sa.String(length=255), nullable=True, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_org_id", "users", ["org_id"])
    op.create_index("ix_users_email", "users", ["email"])
    op.create_index("ix_users_org_dept", "users", ["org_id", "department_id"])

    op.create_table(
        "group_memberships",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("group_id", _uuid_type(), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_id", "user_id", name="uq_group_membership"),
    )
    op.create_index("ix_group_memberships_group_id", "group_memberships", ["group_id"])
    op.create_index("ix_group_memberships_user_id", "group_memberships", ["user_id"])

    op.create_table(
        "user_sessions",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True),
        sa.Column("csrf_token_hash", sa.String(length=128), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_token_hash", "user_sessions", ["token_hash"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])
    op.create_index("ix_password_reset_tokens_token_hash", "password_reset_tokens", ["token_hash"])

    op.create_table(
        "documents",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", _uuid_type(), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("owner_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("original_filename", sa.String(length=500), nullable=False),
        sa.Column("current_version_id", _uuid_type(), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=True),
        sa.Column("category_confidence", sa.Float(), nullable=True),
        sa.Column("category_verified_by", _uuid_type(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("classification_level", sa.String(length=32), nullable=False, server_default="department"),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_org_id", "documents", ["org_id"])
    op.create_index("ix_documents_org_dept_status", "documents", ["org_id", "department_id", "status"])
    op.create_index("ix_documents_org_owner", "documents", ["org_id", "owner_id"])

    op.create_table(
        "document_versions",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("document_id", _uuid_type(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(length=500), nullable=False),
        sa.Column("declared_mime", sa.String(length=255), nullable=True),
        sa.Column("detected_mime", sa.String(length=255), nullable=False),
        sa.Column("file_ext", sa.String(length=24), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("storage_backend", sa.String(length=32), nullable=False),
        sa.Column("malware_scan_status", sa.String(length=32), nullable=False, server_default="quarantined"),
        sa.Column("malware_scan_detail", sa.String(length=255), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("extraction_method", sa.String(length=120), nullable=True),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("text_char_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processing_status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("created_by", _uuid_type(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_id", "version_number", name="uq_doc_version_number"),
    )
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
    op.create_index("ix_document_versions_org_id", "document_versions", ["org_id"])
    op.create_index("ix_doc_versions_org_sha256", "document_versions", ["org_id", "sha256_hash"])

    if dialect != "sqlite":
        op.create_foreign_key(
            "fk_documents_current_version",
            "documents",
            "document_versions",
            ["current_version_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "document_access_policies",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("document_id", _uuid_type(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("principal_type", sa.String(length=32), nullable=False),
        sa.Column("principal_id", _uuid_type(), nullable=False),
        sa.Column("permission", sa.String(length=32), nullable=False),
        sa.Column("granted_by", _uuid_type(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_id", "principal_type", "principal_id", "permission", name="uq_doc_acl_entry"),
    )
    op.create_index("ix_document_access_policies_document_id", "document_access_policies", ["document_id"])
    op.create_index("ix_doc_acl_lookup", "document_access_policies", ["principal_type", "principal_id", "document_id"])

    op.create_table(
        "document_metadata",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("document_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="heuristic"),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value_json", _json_type(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_document_metadata_document_version_id", "document_metadata", ["document_version_id"])
    op.create_index("ix_document_metadata_org_id", "document_metadata", ["org_id"])

    op.create_table(
        "duplicate_candidates",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("match_type", sa.String(length=32), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", _uuid_type(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_version_id", "target_version_id", "match_type", name="uq_dup_pair"),
    )
    op.create_index("ix_duplicate_candidates_org_id", "duplicate_candidates", ["org_id"])

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("celery_task_id", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("current_stage", sa.String(length=64), nullable=False, server_default="queued"),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=1000), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ingestion_jobs_org_id", "ingestion_jobs", ["org_id"])
    op.create_index("ix_ingestion_jobs_document_version_id", "ingestion_jobs", ["document_version_id"])
    op.create_index("ix_ingestion_jobs_status", "ingestion_jobs", ["status"])

    op.create_table(
        "document_chunks",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", _uuid_type(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_tsv", _tsvector_type(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("section_path", sa.String(length=1000), nullable=True),
        sa.Column("sheet_name", sa.String(length=255), nullable=True),
        sa.Column("row_start", sa.Integer(), nullable=True),
        sa.Column("row_end", sa.Integer(), nullable=True),
        sa.Column("element_type", sa.String(length=32), nullable=False, server_default="paragraph"),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_version_id", "chunk_index", name="uq_chunk_version_idx"),
    )
    op.create_index("ix_chunks_org_doc_ver", "document_chunks", ["org_id", "document_id", "document_version_id"])
    if dialect == "postgresql":
        op.execute("CREATE INDEX ix_chunks_content_tsv ON document_chunks USING gin (content_tsv)")

    op.create_table(
        "embedding_records",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("chunk_id", _uuid_type(), sa.ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", _uuid_type(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version_id", _uuid_type(), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("embedding_model", sa.String(length=120), nullable=False),
        sa.Column("embedding_version", sa.String(length=64), nullable=False, server_default="v1"),
        sa.Column("dimensions", sa.Integer(), nullable=False, server_default="1024"),
        sa.Column("embedding", _vector_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("chunk_id", "embedding_model", "embedding_version", name="uq_embedding_chunk_model"),
    )
    op.create_index("ix_embeddings_org_doc_ver", "embedding_records", ["org_id", "document_id", "document_version_id"])
    if dialect == "postgresql":
        op.execute(
            "CREATE INDEX ix_embeddings_hnsw_cosine ON embedding_records USING hnsw (embedding vector_cosine_ops)"
        )

    op.create_table(
        "search_history",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("query_text", sa.String(length=1000), nullable=False),
        sa.Column("search_mode", sa.String(length=32), nullable=False, server_default="hybrid"),
        sa.Column("filters_json", _json_type(), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_search_history_org_id", "search_history", ["org_id"])
    op.create_index("ix_search_history_user_id", "search_history", ["user_id"])

    op.create_table(
        "conversations",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("scope_document_ids", _uuid_list_type(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_conversations_org_id", "conversations", ["org_id"])
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])

    op.create_table(
        "chat_messages",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("conversation_id", _uuid_type(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations_json", _json_type(), nullable=False),
        sa.Column("retrieval_metadata_json", _json_type(), nullable=False),
        sa.Column("model_used", sa.String(length=120), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_messages_conversation_id", "chat_messages", ["conversation_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", _uuid_type(), primary_key=True),
        sa.Column("org_id", _uuid_type(), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_user_id", _uuid_type(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_type", sa.String(length=96), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("details_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_org_created", "audit_logs", ["org_id", "created_at"])
    op.create_index("ix_audit_event_outcome", "audit_logs", ["event_type", "outcome"])

    # Seed canonical enterprise RBAC roles
    import json

    roles_table = sa.table(
        "roles",
        sa.column("id", _uuid_type()),
        sa.column("name", sa.String(64)),
        sa.column("description", sa.String(255)),
        sa.column("permissions_json", _json_type() if dialect == "postgresql" else sa.Text()),
    )
    canonical_roles = [
        ("system_admin", "Full organization administrator", ["*"]),
        ("department_admin", "Department document and member administrator", ["dept:*", "docs:manage"]),
        ("document_manager", "Upload, version, classify, and manage document policies", ["docs:create", "docs:manage"]),
        ("employee", "Standard employee access to authorized documents", ["docs:read", "docs:create_own"]),
        ("read_only_auditor", "Read-only audit log and compliance reviewer", ["audit:read", "docs:read_audit"]),
    ]
    for name, desc, perms in canonical_roles:
        encoded_perms = json.dumps(perms)
        perms_expr = (
            sa.cast(sa.literal(encoded_perms, sa.Text()), postgresql.JSONB())
            if dialect == "postgresql"
            else sa.literal(encoded_perms, sa.Text())
        )
        op.execute(
            roles_table.insert().values(
                id=uuid.uuid5(uuid.NAMESPACE_DNS, f"data-extractor.role.{name}"),
                name=name,
                description=desc,
                permissions_json=perms_expr,
            )
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "sqlite":
        op.drop_constraint("fk_documents_current_version", "documents", type_="foreignkey")
    op.drop_table("audit_logs")
    op.drop_table("chat_messages")
    op.drop_table("conversations")
    op.drop_table("search_history")
    op.drop_table("embedding_records")
    op.drop_table("document_chunks")
    op.drop_table("ingestion_jobs")
    op.drop_table("duplicate_candidates")
    op.drop_table("document_metadata")
    op.drop_table("document_access_policies")
    op.drop_table("document_versions")
    op.drop_table("documents")
    op.drop_table("password_reset_tokens")
    op.drop_table("user_sessions")
    op.drop_table("group_memberships")
    op.drop_table("users")
    op.drop_table("groups")
    op.drop_table("departments")
    op.drop_table("roles")
    op.drop_table("organizations")
