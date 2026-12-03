# Threat Model

## Protected Assets

1. Confidential uploaded corporate documents (contracts, HR records, financial tables, credentials).
2. Extracted full text, structured fields, and future vector embeddings/chunks.
3. User credentials (Argon2id hashes), session tokens, and CSRF secrets.
4. Immutable security audit logs (`audit_logs`).

## Threat Matrix & Mitigations

| Threat | Attack Vector | Control Implemented (Stage 1) | Remaining Stage 2–5 Work |
|---|---|---|---|
| **Unauthenticated Data Access** | Direct calls to `/api/extract`, `/api/v1/documents`, `/api/analyze`, `/api/export/*` | Session cookie auth required by default (`ALLOW_ANONYMOUS_LEGACY_EXTRACT=false`) + audit events on 401. | SSO/OIDC adapter via `users.oidc_subject` when required. |
| **Cross-Tenant / Cross-Dept Leakage** | Accessing another org's or department's document ID | SQLAlchemy repository predicates filter every read/download/delete by `org_id`, `department_id`, `classification_level`, and `document_access_policies`. | Enforce same SQL predicates inside Stage 3 pgvector/FTS retrieval queries. |
| **Privilege Escalation via CSRF** | Cross-site POST/DELETE using ambient browser cookie | `SameSite=Lax` cookie + mandatory `X-CSRF-Token` constant-time hash check. | — |
| **LLM-Generated RCE (`PandasAI`)** | Malicious prompt or spreadsheet cell triggering arbitrary Python | Removed `PandasAI` completely; replaced with deterministic Pandas + AST-validated read-only DuckDB (`enable_external_access=false`). | — |
| **Malicious File Upload / Bombs** | Polyglot PDFs, XXE inside DOCX/XLSX, zip bombs, pixel bombs, path traversal | Magic bytes + `defusedxml` + bounded streaming decompression + `MAX_IMAGE_PIXELS` + `MAX_PDF_PAGES` + filename traversal rejection. | Run Stage 2 worker in non-root container with seccomp/memory cgroup limits. |
| **Unscanned Malware Processing** | Uploading malware when AV service is offline | Fail-closed `quarantine_if_unavailable` policy blocks extraction/download (`423`/`403`) until scanned clean. | ClamAV automated re-scan queue in Stage 2. |
| **XSS via PDF Link / Formula Injection** | `javascript:` annotation in PDF or `=CMD()` in CSV export | `http:`/`https:` scheme allowlist (`new URL()`), RFC 4180 CSV quoting + formula prefix neutralization. | CSP headers on static hosting/Nginx in Stage 5. |
| **Prompt Injection in RAG** | Instructions hidden in uploaded documents | Reserved for Stage 3: untrusted `<evidence>` delimiters, zero tool calls, schema-validated citation verification. | Implement & test with malicious document fixtures in Stage 3. |
| **Confidential Data in Logs / Browser** | Logging text bodies or caching docs in `localStorage` | Structlog key redaction (`extracted_text`, `password`, `token`); removed automatic `localStorage` doc cache from `App.tsx`. | Audit Stage 3/4 LLM/retrieval logs to guarantee zero content leakage. |
