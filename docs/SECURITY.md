# Security Architecture & Controls

## 1. Authentication & Session Management

- **Password Hashing**: Argon2id via `argon2-cffi` (`time_cost=3`, `memory_cost=65536`, `parallelism=4`) with minimum 12-character policy and mixed-character check ([backend/app/core/security.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/core/security.py)).
- **Opaque Sessions**: 256-bit `secrets.token_urlsafe(32)` tokens stored exclusively as SHA-256 digests in `user_sessions` ([backend/app/models/auth.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/models/auth.py)). Cookies are `HttpOnly`, `SameSite=Lax` (configurable `Strict`), and `Secure=true` enforced in staging/production.
- **CSRF Protection**: State-changing authenticated endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require `X-CSRF-Token` verified in constant time against the session's `csrf_token_hash`.
- **Brute-Force Defense**: Sliding-window rate limiting on login/password reset (Redis-backed with safe in-memory fallback) plus DB account lockout (`account_lockout_threshold`, `account_lockout_minutes`).
- **Password Reset**: Single-use SHA-256 hashed tokens with expiry (`password_reset_ttl_minutes`) that automatically revoke all existing user sessions on completion.
- **Legacy Endpoint Gating**: `/api/extract`, `/api/export/*`, and `/api/analyze` require authentication by default (`ALLOW_ANONYMOUS_LEGACY_EXTRACT=false`). Production configurations refuse to start if anonymous mode is enabled.

## 2. Authorization (RBAC + Document ACLs)

Initial roles seeded deterministically by migration `0001_initial_enterprise`:

| Role | Scope & Permissions |
|---|---|
| `system_admin` | Full administration and document access within own `org_id` (never cross-org). |
| `department_admin` | Manage department users/groups and non-restricted department documents within own `department_id`. |
| `document_manager` | Upload, version, and manage policies for owned/department documents. |
| `employee` | Upload/read own documents, `public_internal` org documents, `department` documents in own department, and explicitly shared `document_access_policies`. |
| `read_only_auditor` | Read audit logs and non-restricted org metadata/documents (or explicitly granted docs); strictly denied on all uploads/mutations. |

All document access predicates are evaluated inside PostgreSQL SQL queries in [backend/app/repositories/document_repo.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/repositories/document_repo.py), never by client-side filtering.

## 3. Upload Hardening & Malware Quarantine

- **Streaming Size Guard**: Chunks read incrementally up to `MAX_FILE_MB` (default 20 MB), aborting early with HTTP `413` ([backend/app/services/upload_guard.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/upload_guard.py)).
- **Path Traversal Prevention**: Rejects `..`, `/`, `\`, and NUL/control characters in upload filenames; stores files under randomized UUID keys (`<org_id>/<doc_id>/<version_id>/<uuid>.bin`) outside public static paths.
- **Magic Bytes & Bomb Limits**:
  - PDF: `%PDF-` signature, `pymupdf` open check, encrypted PDF rejection, `MAX_PDF_PAGES` cap (default 200).
  - DOCX / XLSX: `PK` archive signature, actual decompressed byte limit (`MAX_ARCHIVE_UNCOMPRESSED_MB`), entry count limit, compression ratio cap, path traversal rejection inside zip members, and `defusedxml` parsing of XML entries to stop XXE/entity bombs.
  - Images: `filetype` magic check, `Image.MAX_IMAGE_PIXELS` cap (default 40M pixels), `Image.verify()`.
  - TXT / CSV: binary magic rejection, NUL byte rejection, UTF-8 validation.
- **Fail-Closed Malware Gate**: Under `MALWARE_SCAN_POLICY=quarantine_if_unavailable` (default), if ClamAV is unavailable, unhealthy, or times out, `/api/v1/documents` retains the file in `quarantined` status without extracting text, and `/api/extract` & `/api/analyze` reject processing with HTTP `423 Locked`.

## 4. Client-Side & Export Security

- Extracted PDF annotations and URLs are restricted to `http:` and `https:` protocols (`sanitizeSafeHttpUrl` in [frontend/src/documentParser.ts](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/src/documentParser.ts)), preventing `javascript:`/`data:` URI XSS.
- CSV exports on both backend (`neutralize_csv_cell`) and frontend (`sanitizeCsvCell`) prefix `=`, `+`, `-`, `@`, `\t`, `\r` with `'` and quote per RFC 4180.
- HTTP responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Cache-Control: no-store`, and HSTS in staging/production.

## 5. Safe Tabular Analytics (No Arbitrary Code Execution)

Host-side `PandasAI` code execution has been removed. `/api/analyze` and `/api/v1/analytics/dataset` combine deterministic Pandas summaries with `sqlglot` AST-validated read-only DuckDB queries locked to table `dataset` with `enable_external_access = false`, `allow_unsigned_extensions = false`, `allow_community_extensions = false`, `autoinstall_known_extensions = false`, `autoload_known_extensions = false`, `max_temp_directory_size = '0B'`, `threads = 1`, `memory_limit = '128MB'`, `lock_configuration = true`, table/join caps, and a 5-second interrupt timeout ([backend/app/services/analytics.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/analytics.py)).
