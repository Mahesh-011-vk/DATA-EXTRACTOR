# Database Schema Design

Managed with SQLAlchemy 2.0 ([backend/app/models/](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/models)) and Alembic ([0001_initial_enterprise_schema.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/alembic/versions/0001_initial_enterprise_schema.py) + [0002_rag_chunk_hash_and_dept.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/alembic/versions/0002_rag_chunk_hash_and_dept.py)). Target production engine: **PostgreSQL 16 + `pgvector` 0.8.7**.

## Core Table Groups (Migration `0001_initial_enterprise`)

1. **Identity & RBAC**:
   - `organizations` (`id` UUID PK, `name`, `slug` UNIQUE, `retention_days`, `settings_json`, `created_at`)
   - `departments` (`id` UUID PK, `org_id` FK, `name`, `code`, `UNIQUE(org_id, code)`)
   - `roles` (`id` UUID PK, `name` UNIQUE [`system_admin`, `department_admin`, `document_manager`, `employee`, `read_only_auditor`], `permissions_json`)
   - `groups`, `group_memberships` (`UNIQUE(group_id, user_id)`)
   - `users` (`id` UUID PK, `org_id` FK, `department_id` FK, `role_id` FK, `email` UNIQUE, `password_hash` Argon2id, `oidc_subject` UNIQUE NULLABLE, `is_active`, `failed_login_count`, `locked_until`, `last_login_at`)
   - `user_sessions` (`token_hash` UNIQUE, `csrf_token_hash`, `expires_at`, `revoked_at`)
   - `password_reset_tokens` (`token_hash` UNIQUE, `expires_at`, `used_at`)
2. **Documents, Immutability & ACLs**:
   - `documents` (`id` UUID PK, `org_id` FK, `department_id` FK, `owner_id` FK, `title`, `original_filename`, `current_version_id` FK -> `document_versions.id`, `category`, `classification_level`, `legal_hold`, `retention_until`, `status`, `deleted_at`)
   - `document_versions` (immutable: `document_id`, `org_id`, `version_number`, `declared_mime`, `detected_mime`, `file_ext`, `size_bytes`, `sha256_hash`, `storage_key` UNIQUE, `storage_backend`, `malware_scan_status`, `language`, `page_count`, `extraction_method`, `extracted_text`, `text_char_count`, `processing_status`, `error_code`, `error_message`, `created_by`; `UNIQUE(document_id, version_number)`, indexed `(org_id, sha256_hash)`)
   - `document_access_policies` (`document_id`, `principal_type`, `principal_id`, `permission`, `granted_by`)
   - `document_metadata` (`document_version_id`, `source`, `key`, `value_json`, `confidence`, `page_number`, `char_start`, `char_end`, `verified`)
   - `duplicate_candidates` (`org_id`, `source_version_id`, `target_version_id`, `match_type`, `similarity_score`, `review_status`)
3. **Ingestion & RAG Tables (Schema Provisioned in `0001`, Extended in `0002`)**:
   - `ingestion_jobs` (`idempotency_key` UNIQUE, `celery_task_id`, `status`, `current_stage`, `progress_pct`, `attempt_count`, `max_attempts`, `error_category`, `error_detail`)
   - `document_chunks` (`department_id` FK added in `0002`, `document_id`, `document_version_id`, `chunk_index`, `content`, `content_hash` SHA-256 + `ix_chunks_org_content_hash` added in `0002`, `content_tsv` `TSVECTOR` + GIN index, `page_start`, `page_end`, `section_path`, `sheet_name`, `row_start`, `row_end`, `element_type`, `char_start`, `char_end`)
   - `embedding_records` (`chunk_id`, `embedding_model`, `embedding_version`, `dimensions` = 1024, `embedding` `VECTOR(1024)` + HNSW `vector_cosine_ops` index)
4. **Search, Conversations & Audit**:
   - `search_history`, `conversations`, `chat_messages`
   - `audit_logs` (append-only security/lifecycle log without confidential document contents)

## Migration Commands

```bash
cd backend
.venv/bin/alembic upgrade head
# Offline SQL inspection for PostgreSQL:
DATABASE_URL="postgresql+psycopg://extractor:change_me_local@localhost:5432/data_extractor" .venv/bin/alembic upgrade head --sql
```
