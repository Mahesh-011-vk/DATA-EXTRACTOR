# Architecture Overview

> **Current Implementation Status:** Full Enterprise Foundation & Secure RAG Engine implemented across React/Vite frontend, FastAPI modular monolith, PostgreSQL 16 (`pgvector` HNSW + GIN `TSVECTOR`), Redis + Celery ingestion worker, ClamAV quarantine gate, Tesseract OCR, and local-first Ollama AI abstractions (`ALLOW_EXTERNAL_AI=false`).

## High-Level Topology

```text
React 19 + TypeScript + Vite (frontend/)
  │  Cookie Session (HttpOnly, SameSite=Lax) + X-CSRF-Token
  ▼
FastAPI Modular Monolith (backend/app/)
  ├── core/          Settings validation, structured redacting logs, Argon2id, rate limiter, headers
  ├── db/            SQLAlchemy 2.0 engine, PG Vector(1024)/TSVECTOR/UUID[] dialect types, health probes
  ├── models/        Organizations, Departments, Roles, Groups, Users, Sessions, Documents, Versions, ACLs, Chunks, Embeddings, Conversations, Audit
  ├── repositories/  Mandatory SQL-level org/dept/ACL filtering before content access or vector/FTS retrieval
  ├── services/      Private storage, ClamAV quarantine, Upload guard, Extraction, Chunking, Indexing, Retrieval, RAG, Evaluation, DuckDB analytics
  ├── workers/       Celery + Redis app + async `ingest_document_version` ingestion worker
  └── api/           Versioned /api/v1/* routes (auth, documents, ingestion, search, chat, conversations, admin, analytics, health) + /api/* legacy bridge
```

## Module Responsibilities

- [backend/app/core/config.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/core/config.py): Startup validation ensuring safe `SECRET_KEY`, `ALLOW_ANONYMOUS_LEGACY_EXTRACT=false`, `MALWARE_SCAN_POLICY!=dev_skip`, `SESSION_COOKIE_SECURE=true` in production, and `ALLOW_EXTERNAL_AI=false` local-host enforcement.
- [backend/app/repositories/document_repo.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/repositories/document_repo.py): Centralizes `DocumentRepository.build_read_acl_clause()` and `has_permission()` so every document listing, read, version check, download, and deletion enforces tenant/org, department, classification, and `document_access_policies` in SQL.
- [backend/app/services/storage.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/storage.py): `StorageBackend` abstraction with `LocalPrivateStorage` (`0o700`/`0o600`, path traversal protection, atomic write) and `S3CompatibleStorage` (`AES256` server-side encryption).
- [backend/app/services/malware.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/malware.py): ClamAV TCP `INSTREAM` scanner with fail-closed `quarantined` state when unavailable, timed out, or errored.
- [backend/app/services/analytics.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/analytics.py): Deterministic Pandas profiler paired with `sqlglot` AST-validated, read-only in-memory DuckDB queries (`threads=1`, `memory_limit=128MB`, `enable_external_access=false`, `lock_configuration=true`).
