# Testing & Verification Guide

## 1. Backend Test Suite (`pytest`)

Run unit, API, auth, RBAC/ACL, upload security, malware quarantine, Alembic migration, and DuckDB SQL AST validation tests:

```bash
cd backend
.venv/bin/pytest -v -rs
```

### Live PostgreSQL 16 + pgvector, Redis, and ClamAV Verification

When Docker Compose (`--profile security`) is running:

```bash
cd backend
TEST_DATABASE_URL="postgresql+psycopg://extractor:change_me_local@127.0.0.1:5432/data_extractor" \
TEST_REDIS_URL="redis://127.0.0.1:6379/0" \
TEST_CLAMAV_HOST="127.0.0.1" \
TEST_CLAMAV_PORT="3310" \
  .venv/bin/pytest -v -rs
```

## 2. Frontend Test Suite & Build Verification

```bash
cd frontend
./node_modules/.bin/tsc --noEmit
npm test
npm run build
```

## 3. Stage 1 Security Coverage Map

- Unauthenticated denial & audit logging -> `tests/test_auth_and_security.py`
- CSRF protection on cookie mutations -> `tests/test_auth_and_security.py`
- Session logout revocation & expiration -> `tests/test_auth_and_security.py`
- Login rate limit (`429`) & account lockout -> `tests/test_auth_and_security.py`
- Password reset & session invalidation -> `tests/test_auth_and_security.py`
- Role boundaries (`read_only_auditor`, `department_admin`) -> `tests/test_auth_and_security.py`
- Cross-org, cross-dept, cross-user confidential isolation & group ACL sharing -> `tests/test_rbac_acl_and_storage.py`, `tests/test_health_clamav_and_group_acl.py`
- Immutable versions, SHA-256 duplicate tracking & complete deletion -> `tests/test_rbac_acl_and_storage.py`
- Traversal, spoofed signature/MIME, XXE DOCX, oversized file, PDF page limit, pixel limit -> `tests/test_upload_malware_and_legacy.py`, `tests/test_health_clamav_and_group_acl.py`
- ClamAV unavailable fail-closed quarantine & infected file blocking -> `tests/test_upload_malware_and_legacy.py`, `tests/test_health_clamav_and_group_acl.py`
- DuckDB SQL AST allowlist blocking `DROP`, `ATTACH`, `COPY`, `read_csv`, `glob`, `duckdb_secrets`, `PRAGMA` -> `tests/test_analytics_duckdb.py`
- XSS `javascript:` link filtering & CSV formula injection neutralization -> `frontend/src/test/security.test.ts`
