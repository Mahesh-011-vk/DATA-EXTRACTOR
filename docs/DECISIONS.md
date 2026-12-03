# Architectural Decision Records (Stage 1)

## ADR-001: Standardize on Python 3.12 with `pandas>=2.2,<3.0` and `uv` Lockfiles
- **Decision**: Standardize local and Docker environments on Python 3.12 (`backend/.python-version`, `backend/pyproject.toml`, `backend/requirements.lock`, `backend/requirements-dev.lock`) and constrain `pandas>=2.2,<3.0` (`2.3.3` resolved).
- **Rationale**: Prevents Python 3.13/3.14 and Pandas 3.x ABI incompatibilities across data/ML dependencies while guaranteeing identical package graphs on Apple Silicon macOS and Linux Docker containers.

## ADR-002: PostgreSQL 16 + pgvector, Redis + Celery, and Optional ClamAV in Docker Compose
- **Decision**: Use `pgvector/pgvector:pg16`, `redis:7-alpine`, Celery workers, and optional `clamav/clamav:stable` (`security` profile) via [docker-compose.yml](file:///Users/maheshs/Downloads/data-extractor-ai/docker-compose.yml).
- **Rationale**: Avoids unnecessary separate vector databases (`Qdrant` / `OpenSearch`) by combining relational RBAC, HNSW dense vectors, and GIN full-text search in one ACID transaction boundary.

## ADR-003: Local-First AI Providers via Ollama (`ALLOW_EXTERNAL_AI=false`)
- **Decision**: Default `AI_PROVIDER=ollama` bound to localhost (`127.0.0.1:11434`) with `bge-m3` embeddings and `qwen3.5:4b` chat (configurable to `qwen3.5:9b`), rejecting external providers or remote hosts unless `ALLOW_EXTERNAL_AI=true`.
- **Rationale**: Ensures confidential company documents never egress to third-party APIs silently.

## ADR-004: Default-Deny Authentication on All Document & Legacy Extraction Endpoints
- **Decision**: Require session + CSRF authentication on `/api/v1/*` and `/api/extract`, `/api/export/*`, `/api/analyze` (`ALLOW_ANONYMOUS_LEGACY_EXTRACT=false` by default; rejected outright in `staging`/`production`).
- **Rationale**: Prevents unauthenticated extraction, storage abuse, and unauthorized data processing.

## ADR-005: Fail-Closed Malware Quarantine Gate
- **Decision**: Default `MALWARE_SCAN_POLICY=quarantine_if_unavailable`. If ClamAV is down, errored, or timed out, files are quarantined (`423` on legacy extract/download, `202` quarantined state without text extraction on enterprise upload). `dev_skip` is rejected in `staging`/`production`.
- **Rationale**: Guarantees no unscanned file enters extraction, OCR, or RAG indexing.

## ADR-006: Remove PandasAI Execution; Replace with Deterministic Pandas + Sandboxed DuckDB
- **Decision**: Remove `pandasai` and `pandasai-litellm` arbitrary host Python execution; preserve `/api/analyze` using deterministic Pandas profiling plus `sqlglot` AST-validated read-only DuckDB queries (`enable_external_access=false`, `lock_configuration=true`).
- **Rationale**: Eliminates prompt-injected RCE while keeping reliable, auditable tabular analytics.
