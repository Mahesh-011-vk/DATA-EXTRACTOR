# Extract AI RAG (`extract.ai`) — Hybrid-RAG Document Intelligence Platform

**Turn company documents, PDFs, spreadsheets, and notes into a permission-aware, citation-grounded knowledge base powered by Hybrid Retrieval-Augmented Generation.**

> **Live App:** **https://extract-ai-rouge.vercel.app** *(Unified Vercel SPA + FastAPI Python Serverless API + Neon PostgreSQL `pgvector`)*  
> **Repository:** **https://github.com/Mahesh-011-vk/Extract-AI-RAG**  
> **Status:** Active (`main`; Alembic schema `0004_stored_blobs`; updated `2026-12-06`)

`Extract AI RAG` (`extract.ai`) enables authorized users to upload documents, search across passages and exact codes, and ask natural-language questions backed by **verifiable, page-level citations**. Unlike generic chatbots that guess from pretraining weights, `extract.ai` enforces **organization, department, and document-level permissions inside SQL before retrieval**, combines **dense vector similarity (`pgvector` HNSW)** with **PostgreSQL full-text search (`GIN tsvector`)** via Reciprocal Rank Fusion (`RRF`), and validates every model citation against retrieved `<evidence>` chunks before displaying an answer.

The platform supports **two runtime modes from one codebase**:
1. **Unified Cloud Serverless (Vercel + Neon):** Single-app deployment on Vercel (`Vite React SPA` + `Python 3.12 FastAPI`) backed by Neon PostgreSQL (`pgvector` + `PostgresBlobStorage`), inline ingestion, one-click isolated **Random Workspace Access**, and OpenAI-compatible RAG inference (`gemini-embedding-001` 1024-d + `gemini-2.5-flash` via free Google AI Studio, or Qwen/Mistral/OpenRouter).
2. **Full Local Private Stack (macOS / Docker):** 100% local Ollama inference (`bge-m3` + `qwen3.5:4b`, `ALLOW_EXTERNAL_AI=false`), fail-closed ClamAV antivirus scanning, Tesseract OCR for scanned images/PDFs, Celery + Redis workers, and sandboxed DuckDB analytics.

---

## How RAG Differs from a Normal LLM

- **Normal LLM / Generic Chatbot:** Answers only from static model weights or manual prompt paste. It has no governed access to your private document library, cannot enforce organization/department permissions, and cannot cite verified internal pages.
- **Extract AI RAG (`extract.ai`):** Indexes uploaded documents into PostgreSQL (`pgvector` HNSW + Full-Text Search), **filters authorized documents in SQL first**, retrieves the highest-scoring evidence chunks via Hybrid RRF, wraps them in `<evidence>` delimiters, requires structured grounded output, and **post-validates every citation UUID and page number** before returning the response.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Key Features](#2-key-features)
3. [Why RAG Instead of a Normal LLM?](#3-why-rag-instead-of-a-normal-llm)
4. [How It Works](#4-how-it-works)
5. [Technology Stack](#5-technology-stack)
6. [Evaluation and Verification](#6-evaluation-and-verification)
7. [Security Architecture](#7-security-architecture)
8. [Application Usage Guide](#8-application-usage-guide)
9. [Unified Vercel Cloud Deployment](#9-unified-vercel-cloud-deployment)
10. [Local Installation and Setup](#10-local-installation-and-setup)
11. [Environment Variables](#11-environment-variables)
12. [Repository Structure](#12-repository-structure)
13. [API Documentation](#13-api-documentation)
14. [Current Status and Limitations](#14-current-status-and-limitations)
15. [Roadmap](#15-roadmap)
16. [License and Contribution](#16-license-and-contribution)

---

## 1. Project Overview

### What It Does & Problems It Solves
Important institutional details live buried inside multi-page PDFs, Word contracts, policy manuals, and multi-sheet Excel workbooks. Keyword-only filename search misses paraphrased questions, while pasting internal documents into public chat windows breaks tenant boundaries and traceability.

`Extract AI RAG` addresses this end to end:
1. **Ingest & Organize Documents:** Upload, validate, extract text/tables/sheets, store binaries safely (`PostgresBlobStorage` in serverless mode, local private disk or S3 locally/self-hosted), and manage immutable versions (`v1`, `v2`, ...).
2. **Hybrid Search (`Find Documents`):** Combine conceptual cosine similarity (`pgvector` `1024`-d HNSW) with exact keyword and identifier matching (`GIN tsvector`).
3. **Grounded RAG Q&A (`Ask AI`):** Ask multi-turn questions across all accessible workspace files or selected document comparisons with clickable source/page cards, conflict detection (`conflicts_detected`), and automatic evidence-missing refusal (`grounded: false`).

### Access Modes
- **Instant Random Workspace Access (`Enter Random Workspace`):** Creates a private, isolated tenant (`Workspace <HEX>`, `org_id`-scoped) in one click without requiring a pre-created password—ideal for trying the deployed app immediately.
- **Enterprise Sign In:** Role-based accounts (`system_admin`, `department_admin`, `document_manager`, `employee`, `read_only_auditor`) managed within an organization.

---

## 2. Key Features

### Implemented Core Capabilities
- **Enterprise Document Library (`My Documents`)**: Searchable, sortable, filterable vault with upload guardrails (`20 MB` default limit, magic-byte/MIME validation, decompression/PDF/pixel bomb checks), immutable version history, `Preview`/`Open` actions, per-user/department/group access sharing, `Reindex`, and `legal_hold` deletion protection.
- **Pure-Python & Full Multi-Format Extraction**: Extracts text, headings, and structured Markdown tables across **PDF** (`PyMuPDF`), **Word** (`.docx` via `python-docx`), **CSV** (stdlib `csv` + `Pandas` locally), **Excel** (`.xlsx` via `openpyxl`), **UTF-8 text**, and locally via **Tesseract OCR** for images and scanned PDF pages (optional in lean serverless builds).
- **Structure-Aware Document Chunking**: Token-bounded splitting ([backend/app/services/chunking.py](backend/app/services/chunking.py)) preserving headings (`section_path`), repeated Markdown table headers, Excel `sheet_name`/row ranges, page ranges, and SHA-256 `content_hash` values for embedding reuse.
- **1024-Dimensional Vector Embeddings + Caching**:
  - **Cloud / Vercel:** `OpenAICompatibleEmbeddingProvider` supporting `gemini-embedding-001` (`dimensions=1024` forwarded cleanly), `mistral-embed`, `baai/bge-m3`, `qwen3-embedding-0-6b`, and OpenAI `text-embedding-3-*`.
  - **Local Private:** `OllamaEmbeddingProvider` running local `bge-m3`.
  - Caches reusable `EmbeddingRecord` vectors keyed by `(org_id, content_hash, embedding_model, embedding_version, dimensions)`.
- **PostgreSQL + `pgvector` HNSW & GIN FTS Indexing**: Stores chunks and embeddings natively inside PostgreSQL (`ix_embeddings_hnsw_cosine` and `ix_chunks_content_tsv`) with automatic active-version superseding.
- **Hybrid Semantic + Keyword Retrieval (`RRF`)**: Reciprocal Rank Fusion (`k = 60`) merging semantic cosine similarity results with PostgreSQL English full-text search + exact identifier boosting, gated by similarity threshold (`RAG_MIN_SEMANTIC_SIMILARITY=0.42`) and score-margin pruning (`RAG_SCORE_MARGIN_DROP=0.14`).
- **Grounded RAG Chat & Prompt-Injection Defense (`Ask AI`)**: Sends XML-escaped `<evidence>[UNTRUSTED DOCUMENT EXCERPT]...</evidence>` blocks to the configured chat model (`gemini-2.5-flash` / Qwen), validates JSON output, checks every citation ID/page against retrieved chunks (`validate_and_ground_response`), surfaces multi-document conflicts, and refuses unsupported claims.
- **Dual Ingestion Modes**:
  - **Serverless Inline Mode (`SERVERLESS_SYNC_INGESTION=true`)**: Indexes uploads immediately inside the request lifecycle on Vercel without Redis or Celery.
  - **Async Worker Mode**: Redis broker + Celery worker (`app.workers.ingest_document_version`) with persistent `ingestion_jobs` progress polling for local/container deployments.
- **PostgreSQL Blob Storage (`STORAGE_BACKEND=postgres`)**: Stores binary uploads directly in the `stored_blobs` table (`0004_stored_blobs`) so serverless deployments need no local ephemeral filesystem or separate storage service (alongside `local` and `s3` storage backends).
- **Extracted Data & Local Analytics**: Extracts contacts, dates, monetary values, identifiers, and headings with formula-safe **CSV/JSON/TXT** export; local/full worker runtimes also enable `DuckDB` + `Pandas` + `sqlglot` AST-validated read-only analytics (`/api/v1/analytics/dataset`).

### Optional / Configurable Features
- **Cross-Encoder Reranker (`RAG_RERANKER_ENABLED=false`)**: Uses the Hybrid RRF baseline by default.
- **Malware Scanning Policy**: Defaults to `quarantine_if_unavailable` (fail-closed `ClamAV` `INSTREAM` scan returning `HTTP 423`) in Docker/local stacks, and `upload_guard_only` (magic-byte, extension, size, and bomb guard without `clamd`) on serverless Vercel deploys.

---

## 3. Why RAG Instead of a Normal LLM?

| Evaluation Dimension | Normal Standalone LLM / Chatbot | `Extract AI RAG` (`extract.ai`) |
|---|---|---|
| **Private document access** | Only what fits in a single manual paste | Indexed inside PostgreSQL `pgvector` + `stored_blobs` / private storage |
| **Multi-document search** | Limited to prompt window | Hybrid HNSW vector + GIN full-text search across uploaded PDFs, DOCX, CSV, XLSX |
| **Up-to-date revisions** | Static model cutoff | Immutable `v1`, `v2`, ... versions; search/chat only reads active `current_version_id` |
| **Source citations** | No verifiable page or sheet links | Clickable source cards with document, version, page/sheet/row, and snippet |
| **Permission & tenant boundaries** | Shared or unisolated context | `org_id`, department, classification, and ACL policies filtered inside SQL before ranking |
| **Unsupported questions** | Often fabricates plausible answers | Explicitly marks `grounded: false` with empty citations when evidence is absent |

> **Accuracy Note:** Grounded RAG, strict citation verification, and similarity thresholds significantly reduce unsupported answers compared to an ungrounded LLM, **but do not guarantee zero hallucinations**. Always inspect the linked source snippets directly.

---

## 4. How It Works

```mermaid
flowchart TB
    subgraph ING["Document Ingestion Pipeline (Inline Serverless or Celery Worker)"]
        A1["Uploaded File (PDF, DOCX, TXT, CSV, XLSX, Images)"] --> A2["POST /api/v1/documents Guardrails (20 MB, MIME, Bomb Checks)"]
        A2 --> A3{"Malware Policy"}
        A3 -->|clamav / quarantine_if_unavailable fail| A3Q["Quarantined (HTTP 423 Blocked)"]
        A3 -->|clean or upload_guard_only| A4["Blob Storage (PostgreSQL stored_blobs / Local / S3)"]
        A4 --> A5["Text & Structure Extraction (PyMuPDF, python-docx, csv, openpyxl, optional OCR)"]
        A5 --> A6["Structure-Aware Chunking + SHA-256 content_hash"]
        A6 --> A7["1024-d Embeddings (Gemini / OpenAI-Compat / Local BGE-M3)"]
        A7 --> A8["PostgreSQL + pgvector HNSW Index (ix_embeddings_hnsw_cosine)"]
        A6 --> A9["PostgreSQL GIN Full-Text Index (tsvector + Exact Identifiers)"]
    end

    subgraph QA["Permission-First Question-Answering Pipeline"]
        Q1["User Question"] --> Q2["Session Cookie + X-CSRF-Token Auth"]
        Q2 --> Q3["SQL ACL & Tenant Filter (org_id, dept, classification, policies, active clean version)"]
        Q3 --> Q4["Semantic Retrieval (pgvector HNSW)"]
        Q3 --> Q5["Keyword Retrieval (GIN FTS + Code Match)"]
        Q4 --> Q6["Hybrid RRF Fusion (k=60 + Threshold/Margin Gating)"]
        Q5 --> Q6
        Q6 --> Q7["Top-K Escaped <evidence> Excerpts"]
        Q7 --> Q8["Chat Model (Gemini 2.5 Flash / Qwen / Local Ollama qwen3.5:4b)"]
        Q8 --> Q9["Citation UUID & Page Validator -> Grounded Answer + Citations or Refusal"]
    end
```

---

## 5. Technology Stack

| Layer | Technologies Used |
|---|---|
| **Frontend** | React `19.3.0`, TypeScript, Vite `8.3.4`, `lucide-react` |
| **Backend API** | Python `3.12`, FastAPI, Pydantic v2 (`pydantic-settings`), SQLAlchemy `2.0`, Alembic (`0004_stored_blobs`), `structlog`, `httpx` |
| **Cloud / Serverless Hosting** | Vercel (Vite static output + `api/index.py` Python 3.12 Serverless Function), Neon Serverless PostgreSQL + `pgvector` |
| **AI Inference (RAG)** | **Cloud:** OpenAI-compatible HTTP client (`gemini-embedding-001` 1024-d + `gemini-2.5-flash` via Google AI Studio; supports Mistral, OpenRouter, Neon AI Gateway)<br>**Local:** Ollama (`bge-m3` + `qwen3.5:4b`) |
| **Retrieval & Storage** | PostgreSQL `pgvector` (`HNSW` cosine index), PostgreSQL `GIN tsvector`, Hybrid RRF (`k=60`), `PostgresBlobStorage` (`stored_blobs`) / local private disk / S3 (`boto3`) |
| **Parsing & Security** | `PyMuPDF`, `python-docx`, `openpyxl`, `csv` (`Pandas` + `DuckDB` + `sqlglot` + `pytesseract` optional for local/worker runtimes), Argon2id, `HttpOnly` session cookies + CSRF double-submit, `ClamAV` (local/Docker) |

---

## 6. Evaluation and Verification

### Latest Automated & Live Verification
- **Backend (`pytest`)**: `60 passed, 4 skipped` across core serverless, config/migrations, auth/security, RBAC/ACL/storage, RAG ingestion/providers, RAG security/retrieval, evaluation, DuckDB analytics, UX APIs, and upload malware guard suites (`test_health_clamav_and_group_acl.py` ClamAV loopback socket test requires running outside restricted socket sandboxes).
- **Frontend**: `npx tsc --noEmit` (clean), `npm test` (`9 passed` across `security.test.ts` and `App.test.tsx`), and `npm run build` (`vite build`) passed.
- **Live Vercel Production Smoke Verification (`https://extract-ai-rouge.vercel.app`, `1140098`)**:
  - `GET /api/v1/health/ready` → `200 OK` (`database: ok`, `pgvector: true`, `storage: postgres`, `gemini-embedding-001`, `gemini-2.5-flash`)
  - `POST /api/v1/auth/workspace-access` → `200 OK` (tenant-isolated workspace session + CSRF cookie)
  - `POST /api/v1/documents` (PDF upload) → `201 Created` (`processing_status: "indexed"`, `progress_pct: 100`)
  - `POST /api/v1/search` (`mode: "semantic"`) → `200 OK` (`semantic_candidate_count: 1`)
  - `POST /api/v1/chat` (`mode: "hybrid"`) → `200 OK` (`grounded: true`, `citations: 1`)

### Local 11-Query Synthetic Benchmark (Apple M3 + PG16 `pgvector` + Ollama `bge-m3` / `qwen3.5:4b`)
Detailed evaluation code lives in [backend/app/services/evaluation.py](backend/app/services/evaluation.py), [backend/tests/test_rag_evaluation.py](backend/tests/test_rag_evaluation.py), and [docs/RAG_EVALUATION.md](docs/RAG_EVALUATION.md). On the 11-query synthetic multi-format benchmark:
- **Hybrid (`RRF k=60`)**: `Recall@5 = 1.0000`, `Precision@5 = 0.9259`, `MRR = 1.0000`, `nDCG@5 = 1.0000`, `0` unauthorized leaks.
- **End-to-End Local Generation (`qwen3.5:4b`)**: `10 / 10` citation accuracy, `9 / 9` answerable grounded questions, `2 / 2` no-answer refusals, `0` leaks.

---

## 7. Security Architecture

Controls are documented in [docs/SECURITY.md](docs/SECURITY.md), [docs/RAG_SECURITY.md](docs/RAG_SECURITY.md), and [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md):

- **Authentication & Sessions:** Argon2id password hashing (`argon2-cffi`), opaque tokens in `HttpOnly` cookies (`de_session`), server-side session revocation (`UserSession`), login rate limiting, and account lockout.
- **CSRF Protection:** `de_csrf` cookie + `X-CSRF-Token` header required on state-changing routes including RAG search/chat and uploads.
- **Multi-Tenant & SQL-First ACLs:** Strict `org_id` tenant boundary across enterprise users and Random Workspaces, plus department/classification/grant filters applied inside SQL before vector or keyword scoring.
- **Immediate Permission Revocation:** Revoking an access grant takes effect immediately and dynamically filters historical conversation citations (`filter_citations_by_current_permissions`).
- **Prompt-Injection Defense & Citation Validation:** Retrieved excerpts are XML-escaped inside `<evidence>` tags and every returned citation UUID/page is verified against actual retrieved chunks.
- **Production Security Invariants:** Staging/production startup rejects weak `SECRET_KEY`, `SESSION_COOKIE_SECURE=false`, `ALLOW_ANONYMOUS_LEGACY_EXTRACT=true`, `MALWARE_SCAN_POLICY=dev_skip`, or external AI endpoints when `ALLOW_EXTERNAL_AI=false`.

---

## 8. Application Usage Guide

| Section | Purpose |
|---|---|
| **Dashboard** | Live document counts (`Total Accessible`, `Indexed & Searchable`, `Being Processed`, `Failed Jobs`), quick `Upload Documents` and `Ask AI a Question` buttons, recent documents, and conversations. |
| **My Documents** | Upload PDF/DOCX/TXT/CSV/XLSX/images, filter and sort files, preview documents, manage versions/access policies, trigger `Reindex`, or delete safely. |
| **Find Documents** | Hybrid search (Semantic `pgvector` + Keyword `GIN FTS`) with snippets, scores, and filters under **Advanced Search & Filters**. |
| **Ask AI** | Conversational Q&A scoped to **All accessible documents** or **Compare Specific Files**, with numbered clickable citations `[1]` and conflict warnings. |
| **Extracted Data** | View detected emails, phones, dates, amounts, identifiers, headings, and full extracted text; export formula-safe **CSV**, **JSON**, or **TXT**. |
| **Administration** | System Health cards across API, Database, storage/workers, malware scanner, AI models, and search index; user/department/group/audit management for admin roles. |

---

## 9. Unified Vercel Cloud Deployment

The project is pre-configured to deploy **both frontend and backend into a single Vercel project** using Neon PostgreSQL (`pgvector`):

1. **Vercel Project Setup (`vercel.json` + root `pyproject.toml` + `api/index.py`):**
   - `frontend/dist` builds via Vite and serves all non-`/api/*` routes.
   - `api/index.py` wraps FastAPI for Vercel Python 3.12 Serverless Functions, runs advisory-locked Alembic migrations (`0004_stored_blobs`) on cold start using `DATABASE_URL_UNPOOLED`, and serves `/api/v1/*` on the same origin cleanly.
2. **Database & Storage:**
   - Connect **Neon Free Postgres** (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`) to your Vercel project and set `STORAGE_BACKEND=postgres` (`stored_blobs` table).
3. **AI Provider (Example: Free Google AI Studio):**
   - Set on Vercel **Production** environment variables and redeploy:
     - `AI_PROVIDER=external_openai`
     - `EMBEDDING_PROVIDER=external_openai`
     - `ALLOW_EXTERNAL_AI=true`
     - `EXTERNAL_AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`
     - `EXTERNAL_AI_API_KEY=<your-google-ai-studio-key>`
     - `EXTERNAL_EMBEDDING_MODEL=gemini-embedding-001` *(or auto-defaulted when using Gemini URL)*
     - `EXTERNAL_CHAT_MODEL=gemini-2.5-flash`
     - `SERVERLESS_SYNC_INGESTION=true`
     - `MALWARE_SCAN_POLICY=upload_guard_only`
     - `ALLOW_INSTANT_WORKSPACE=true` *(enables the **Enter Random Workspace** button on the login screen)*
     - `APP_ENV=production`, `SESSION_COOKIE_SECURE=true`, `SESSION_COOKIE_SAMESITE=lax`, `TRUST_PROXY_HEADERS=true`, and a 32+ char `SECRET_KEY`.

---

## 10. Local Installation and Setup

Complete local guides live in:
- [docs/LOCAL_MACOS_SETUP.md](docs/LOCAL_MACOS_SETUP.md) — Native macOS (Homebrew PostgreSQL 16 + `pgvector`, Redis, ClamAV, Tesseract OCR, Python 3.12 via `uv`, Node/Vite)
- [docs/LOCAL_AI_SETUP.md](docs/LOCAL_AI_SETUP.md) — Local Ollama (`bge-m3` + `qwen3.5:4b`) setup on `127.0.0.1:11434`
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Optional Docker Compose stack (`docker-compose.yml`) and self-hosted hardening checklist

### Quick Local Start (macOS)

```bash
# 1. Start PostgreSQL 16, Redis, ClamAV, and Ollama (bound to loopback)
brew services start postgresql@16
brew services start redis
ollama pull bge-m3 && ollama pull qwen3.5:4b

# 2. Backend venv, migrations, and initial admin
cd backend
uv venv --python 3.12 .venv
uv pip sync --python .venv/bin/python requirements-dev.lock
cp -n .env.macos.example .env && chmod 600 .env   # set local SECRET_KEY and DB password
./.venv/bin/python -m alembic upgrade head
./.venv/bin/python -m app.cli bootstrap-admin \
  --org-name "Local Development" --org-slug "local-development" \
  --dept-code "ADMIN" --dept-name "Administration" --email "admin@example.local"

# 3. Frontend dependencies
cd ../frontend && npm ci
```

Run local processes:
```bash
/opt/homebrew/opt/clamav/sbin/clamd --config-file=/opt/homebrew/etc/clamav/clamd.conf
OLLAMA_HOST=127.0.0.1:11434 ollama serve
cd backend && ./.venv/bin/celery -A app.workers.celery_app worker --loglevel=info --concurrency=2
cd backend && ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
cd frontend && ./node_modules/.bin/vite --host 127.0.0.1 --port 5173
```

---

## 11. Environment Variables

Templates live in [.env.example](.env.example), [backend/.env.example](backend/.env.example), and [backend/.env.macos.example](backend/.env.macos.example). Full definitions live in [backend/app/core/config.py](backend/app/core/config.py). Never commit `.env` or `.env.local` secrets to Git.

| Variable | Example / Default | Description |
|---|---|---|
| `APP_ENV` | `development` / `production` | Controls strict production security checks |
| `SECRET_KEY` | *(32+ random chars)* | Session & password-reset token signing key |
| `DATABASE_URL` | `postgresql+psycopg://...` | Primary PostgreSQL + `pgvector` connection string |
| `DATABASE_URL_UNPOOLED` | `postgresql://...` | Direct unpooled URL preferred by Alembic migrations |
| `STORAGE_BACKEND` | `local` / `s3` / `postgres` | `postgres` (`stored_blobs`) recommended for serverless Vercel deploys |
| `SERVERLESS_SYNC_INGESTION` | `false` / `true` | Runs extraction, chunking & embeddings inline without Celery/Redis |
| `MALWARE_SCAN_POLICY` | `quarantine_if_unavailable` / `upload_guard_only` | Fail-closed ClamAV locally; upload guard in serverless mode (`dev_skip` banned in prod) |
| `ALLOW_INSTANT_WORKSPACE` | `false` / `true` | Enables one-click isolated **Enter Random Workspace** access |
| `AI_PROVIDER` | `ollama` / `external_openai` / `none` | Chat completion provider (`LLM_PROVIDER` alias also accepted) |
| `EMBEDDING_PROVIDER` | `ollama` / `external_openai` / `none` | Embedding provider (`EMBEDDING_DIMENSIONS=1024`) |
| `ALLOW_EXTERNAL_AI` | `false` / `true` | Must be `true` to permit `external_openai` or non-local inference hosts |
| `EXTERNAL_AI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai/` | OpenAI-compatible API base URL |
| `EXTERNAL_AI_API_KEY` | *(secret token)* | API key for external OpenAI-compatible gateway |
| `EXTERNAL_EMBEDDING_MODEL` | `gemini-embedding-001` | 1024-d embedding model name |
| `EXTERNAL_CHAT_MODEL` | `gemini-2.5-flash` | Grounded RAG chat model name |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint (`bge-m3` + `qwen3.5:4b`) |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` | `700` / `100` | Structure-aware chunking parameters |
| `RAG_MIN_SEMANTIC_SIMILARITY` / `RAG_SCORE_MARGIN_DROP` | `0.42` / `0.14` | Cosine similarity floor and pruning threshold |
| `VITE_API_BASE_URL` | *(empty in single-app prod)* | Frontend API origin (`http://127.0.0.1:8000` on loopback) |

---

## 12. Repository Structure

```text
Extract-AI-RAG/
├── api/
│   └── index.py                   # Vercel Python 3.12 FastAPI entrypoint + advisory-locked migrations
├── backend/
│   ├── alembic/versions/          # Schema migrations (0001..0004_stored_blobs)
│   ├── app/
│   │   ├── api/
│   │   │   ├── deps.py            # Session, CSRF, RBAC, and authorization dependencies
│   │   │   ├── legacy.py          # Authenticated compatibility endpoints (/api/extract, /api/export/*)
│   │   │   └── v1/                # auth, documents, ingestion, rag, analytics, admin, health routers
│   │   ├── core/                  # config, exceptions, logging, security headers, rate limiter, Argon2id
│   │   ├── db/                    # SQLAlchemy base & Neon/PostgreSQL NullPool/SQLite session setup
│   │   ├── models/                # auth, document (+ StoredBlob), ingestion, conversation, audit
│   │   ├── repositories/          # SQL-first ACL & document queries (document_repo.py)
│   │   ├── schemas/               # Pydantic request/response contracts
│   │   ├── services/              # extraction, chunking, indexing, retrieval, rag_service, ai_providers, malware, storage, analytics
│   │   ├── workers/               # celery_app.py & ingestion_tasks.py (local/Docker async mode)
│   │   └── cli.py                 # bootstrap-admin CLI command
│   ├── tests/                     # pytest suites (config, auth/RBAC, serverless, RAG eval, live E2E)
│   ├── pyproject.toml             # Full backend/worker dependency spec
│   └── requirements-dev.lock
├── frontend/
│   ├── src/
│   │   ├── api/client.ts          # Same-origin / cookie / CSRF typed API client
│   │   ├── components/            # DashboardHome, DocumentLibrary, FindDocuments, AskAiWorkspace, ExtractedDataView, UploadPanelModal, AdminConsole, HelpCenter
│   │   ├── constants/productCopy.ts # UI status labels, health mapping, classifications
│   │   ├── test/                  # Vitest DOM & security tests
│   │   ├── App.tsx
│   │   └── styles.css
│   └── package.json
├── docs/                          # Architecture, RAG retrieval/security/eval, API, local & deployment guides
├── .github/workflows/ci.yml       # PostgreSQL 16 + pgvector + Redis backend & Vitest frontend CI
├── docker-compose.yml             # Optional multi-container stack (API, Celery, Postgres, Redis, ClamAV, Nginx)
├── pyproject.toml                 # Lean Python 3.12 Vercel dependency manifest (no heavy analytics/worker libs)
├── vercel.json                    # Unified Vite + /api/index.py routing & function config
├── .vercelignore
├── LICENSE                        # MIT License
└── README.md
```

---

## 13. API Documentation

Interactive OpenAPI specifications are served dynamically on running backend instances:
- Swagger UI: `/docs`
- OpenAPI JSON: `/openapi.json`
- Reference doc: [docs/API.md](docs/API.md)

| Category | Key Routes (`/api/v1`) |
|---|---|
| **Authentication & Workspace** | `POST /auth/login`, `POST /auth/workspace-access`, `POST /auth/logout`, `GET /auth/me`, `GET\|PATCH /auth/preferences`, `POST /auth/password-reset/request`, `POST /auth/password-reset/confirm` |
| **Documents** | `POST /documents`, `GET /documents`, `GET /documents/stats`, `GET /documents/principals`, `GET\|DELETE /documents/{doc_id}`, `GET\|POST /documents/{doc_id}/versions`, `GET /documents/{doc_id}/download`, `GET\|POST /documents/{doc_id}/policies`, `DELETE /documents/{doc_id}/policies/{policy_id}`, `POST /documents/{doc_id}/reindex` |
| **Ingestion** | `GET /ingestion/{job_id}` |
| **RAG Search & Chat** | `POST /search` (`hybrid \| semantic \| keyword`), `GET /search/history`, `POST /chat`, `GET\|POST /conversations`, `GET\|DELETE /conversations/{conversation_id}` |
| **Administration & Health** | `GET /admin/overview`, `GET\|POST /admin/users`, `GET\|POST /admin/departments`, `GET\|POST /admin/groups`, `GET /admin/jobs`, `GET /admin/audit-logs`, `GET /health/live`, `GET /health`, `GET /health/ready` |
| **Analytics & Legacy Bridge** | `GET /analytics/health`, `POST /analytics/dataset`, `/api/extract`, `/api/export/{csv,json}` |

---

## 14. Current Status and Limitations

- **Verified Live on Vercel (`https://extract-ai-rouge.vercel.app`)**: React SPA, FastAPI serverless backend, Neon PostgreSQL + `pgvector` HNSW + GIN FTS, `PostgresBlobStorage`, one-click Random Workspace access, PDF extraction/indexing (`gemini-embedding-001`), semantic vector search, and grounded AI Q&A (`gemini-2.5-flash`) with citations.
- **Serverless Mode Scope**:
  - Image/scanned-PDF OCR (`pytesseract`) and DuckDB SQL analytics (`duckdb`/`pandas`/`sqlglot`) are excluded from Vercel's lean Python runtime to stay well within serverless limits—use local macOS or Docker deployments when OCR or DuckDB analytics are needed.
  - Inline ingestion runs synchronously inside `POST /api/v1/documents`, subject to the Vercel function timeout (`maxDuration: 60`s).
- **UI Screenshots**: No screenshot image files are currently committed under `docs/images/`.

---

## 15. Roadmap

- Enable cross-encoder reranking (`BAAI/bge-reranker-v2-m3`) in dedicated GPU/worker deployments.
- Add SAML 2.0 / OIDC enterprise SSO alongside local Argon2id and Random Workspace sessions.
- Add automated cleanup/TTL lifecycle policies for expired Random Workspaces in PostgreSQL.
- Support optional cloud OCR (multimodal PDF fallback) when `pytesseract` binary is unavailable on serverless hosts.

---

## 16. License and Contribution

This project is licensed under the **MIT License** — see [LICENSE](LICENSE).

### Contributing
1. Fork **https://github.com/Mahesh-011-vk/Extract-AI-RAG** and branch off `main`.
2. Never commit `.env`, `.env.local`, API keys, or confidential documents.
3. Verify backend and frontend checks before opening a PR:
   ```bash
   cd backend && ./.venv/bin/python -m pytest -q
   cd frontend && ./node_modules/.bin/tsc --noEmit && npm test && npm run build
   ```
