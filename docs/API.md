# API Reference

OpenAPI interactive docs are served at `/docs` and `/openapi.json`.

## Error Format

All errors return consistent JSON without stack traces or internal DB details:

```json
{
  "detail": "Human-readable error message.",
  "error": {
    "code": "error_code_string",
    "message": "Human-readable error message.",
    "request_id": "32-char-hex"
  }
}
```

## Versioned Endpoints (`/api/v1`)

### Health
- `GET /api/v1/health/live` — Process liveness check (unauthenticated).
- `GET /api/v1/health` and `GET /api/v1/health/ready` — Component health (`database`, `pgvector`, `storage`, `redis`, `malware_scanner`, `ai_provider`).

### Authentication (`/api/v1/auth`)
- `POST /api/v1/auth/login` — Email/password login; sets `HttpOnly` `de_session` cookie and `de_csrf` cookie, returns `user` and `csrf_token`. Rate-limited.
- `POST /api/v1/auth/logout` — Requires session + `X-CSRF-Token`; revokes session and clears cookies.
- `GET /api/v1/auth/me` — Current authenticated user profile.
- `POST /api/v1/auth/password-reset/request` — Issues single-use expiring reset token (never leaked in API response).
- `POST /api/v1/auth/password-reset/confirm` — Validates reset token, updates Argon2id hash, revokes all active sessions.

### Documents (`/api/v1/documents`) — All require auth (+ `X-CSRF-Token` on mutations)
- `POST /api/v1/documents` — Multipart upload (`file`, `classification_level`, `title`, `department_id`). Validates signature/MIME/bombs, checks quotas, scans via ClamAV (`quarantine_if_unavailable`), persists private storage + `Document` + immutable `DocumentVersion` v1. Returns `201` if clean/extracted, `202` if quarantined (`text=null`).
- `GET /api/v1/documents` — Paginated, ACL-filtered listing (`limit`, `offset`, `search`).
- `GET /api/v1/documents/{doc_id}` — ACL-checked detail with extracted text and heuristic fields.
- `GET /api/v1/documents/{doc_id}/versions` — Version history list.
- `POST /api/v1/documents/{doc_id}/versions` — Upload immutable next version (`v2`, `v3`, ...).
- `GET /api/v1/documents/{doc_id}/download` — ACL-checked original file download (`423` if quarantined).
- `GET|POST /api/v1/documents/{doc_id}/policies`, `DELETE /api/v1/documents/{doc_id}/policies/{policy_id}` — Manage document-level ACL entries.
- `DELETE /api/v1/documents/{doc_id}` — Authorized complete deletion of DB rows, chunks, embeddings, conversation scope entries, and private storage bytes (blocked if `legal_hold=true`).
- `POST /api/v1/documents/{doc_id}/reindex` — Queue `202 Accepted` re-ingestion job for an active, clean document (`423` if quarantined).

### Ingestion Status (`/api/v1/ingestion`)
- `GET /api/v1/ingestion/{job_id}` — Authorized `IngestionJobResponse` reporting `status`, `current_stage`, `progress_pct`, `attempt_count`, and redacted `error_category`/`error_detail`.

### Enterprise RAG & Search (`/api/v1`) — Require auth + `X-CSRF-Token` on mutations
- `POST /api/v1/search` — Authorized hybrid (`RRF`), `semantic` (`pgvector`), or `keyword` (`GIN FTS`) search with filters (`document_ids`, `department_id`, `category`, `classification_level`, `element_type`), score breakdowns, and reranker telemetry (`reranker_active`, `reranker_reason`).
- `POST /api/v1/chat` — Grounded conversational RAG returning `answer`, `grounded`, `confidence`, `conflicts_detected`, verified `citations`, `retrieval_metadata`, and model latency/token metrics.
- `GET /api/v1/conversations` — List caller's conversations within their organization.
- `POST /api/v1/conversations` — Create an optional document-scoped conversation (all `scope_document_ids` validated against caller ACL).
- `GET /api/v1/conversations/{conversation_id}` — Owner-only conversation history with live ACL re-verification redacting revoked source citations.
- `DELETE /api/v1/conversations/{conversation_id}` — Owner-only conversation deletion with audit event.

### Analytics (`/api/v1/analytics`)
- `GET /api/v1/analytics/health` — Reports deterministic Pandas + DuckDB availability (`external_ai_enabled: false`).
- `POST /api/v1/analytics/dataset` — Authenticated CSV/XLSX deterministic profiling + optional AST-validated read-only DuckDB `sql` query against table `dataset`.

### Administration (`/api/v1/admin`)
- `GET|POST /api/v1/admin/users` — `system_admin` or dept-scoped `department_admin`.
- `GET|POST /api/v1/admin/departments` — List (authenticated org) / Create (`system_admin`).
- `POST /api/v1/admin/groups`, `POST /api/v1/admin/groups/{group_id}/members/{user_id}` — Group management.
- `GET /api/v1/admin/audit-logs` — `system_admin` or `read_only_auditor`.

## Legacy Compatibility Endpoints (`/api`)

- `GET /api/health` — Preserved health response.
- `POST /api/extract` — Authenticated by default (`ALLOW_ANONYMOUS_LEGACY_EXTRACT=false`), runs upload guard + malware gate (`423` if quarantined), preserves original response schema.
- `POST /api/export/json`, `POST /api/export/csv` — Authenticated by default; CSV neutralizes formula injection.
- `GET /api/analytics/health`, `POST /api/analyze` — Authenticated by default; replaced PandasAI with deterministic Pandas + constrained DuckDB.
