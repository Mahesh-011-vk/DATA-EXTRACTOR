# extract.ai — Enterprise RAG Document Intelligence Platform

**Turn your company's document library into a secure, searchable knowledge base powered by Retrieval-Augmented Generation.**

> **Release Status:** `Enterprise RAG Edition — Development Release` (branch `main`; backend package `1.1.0`, frontend package `1.0.0`, Alembic schema `0003_user_preferences`; no formal Git release tag published yet; documentation updated `2026-12-04`).

`extract.ai` is an **Enterprise Retrieval-Augmented Generation (RAG)** platform that enables authorized employees to search private company documents, retrieve exact source passages, and ask natural-language questions with verifiable, evidence-backed answers and page-level citations. While traditional AI chatbots rely only on static pretraining weights, `extract.ai` enforces **organization, department, and document-level access controls inside SQL before retrieval**, then feeds only verified company excerpts to local open-weights models (`BGE-M3` and `Qwen 3.5 4B`) running privately on your own hardware.

Document extraction, optical character recognition (OCR), classification management, CSV/JSON/TXT export utilities, and constrained tabular analytics operate as supporting infrastructure feeding the core Enterprise RAG knowledge engine.

---

## How RAG Differs from a Normal LLM

- **Normal LLM / Generic Chatbot:** Generates answers solely from its static training memory and whatever text a user manually pastes into a single prompt window. It has no governed access to your company's document library, cannot filter results by employee permissions, and cannot cite live internal page numbers.
- **Enterprise RAG (`extract.ai`):** Indexes your organization's uploaded agreements, policies, spreadsheets, and scanned PDFs into PostgreSQL (`pgvector` + Full-Text Search), **filters candidate passages by caller permissions first**, retrieves the highest-scoring evidence using Hybrid Reciprocal Rank Fusion (`RRF`), supplies those tagged `<evidence>` excerpts to a local LLM, and validates every returned citation against the retrieved source chunks before displaying the answer.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Key Features](#2-key-features)
3. [Why RAG Instead of a Normal LLM?](#3-why-rag-instead-of-a-normal-llm)
4. [How It Works](#4-how-it-works)
5. [Technology Stack](#5-technology-stack)
6. [Screenshots](#6-screenshots)
7. [Evaluation and Benchmarking](#7-evaluation-and-benchmarking)
8. [Security Architecture](#8-security-architecture)
9. [Application Usage Guide](#9-application-usage-guide)
10. [Local Installation and Setup](#10-local-installation-and-setup)
11. [Environment Variables](#11-environment-variables)
12. [Repository Structure](#12-repository-structure)
13. [API Documentation](#13-api-documentation)
14. [Current Project Status and Limitations](#14-current-project-status-and-limitations)
15. [Deployment and Vercel](#15-deployment-and-vercel)
16. [Roadmap](#16-roadmap)
17. [License and Contribution](#17-license-and-contribution)

---

## 1. Project Overview

### What It Does & Problems It Solves
Companies accumulate critical institutional knowledge inside contracts, vendor addenda, HR manuals, spreadsheets, invoices, and scanned PDFs. Searching by filename fails when key clauses or reference codes sit inside page 4 of a scanned PDF or sheet 2 of an Excel workbook, and pasting confidential records into public cloud AI tools introduces severe data-egress and privacy risks.

`extract.ai` solves both problems through an end-to-end **private, permission-aware Enterprise RAG platform**:
1. **Manage company documents:** Securely ingest, malware-scan, version, classify, and share files inside an access-controlled library.
2. **Find information inside company documents:** Run permission-filtered Hybrid Search combining conceptual similarity (`BGE-M3` + `pgvector`) with exact keyword/code matching (`GIN FTS`).
3. **Ask AI with verifiable citations:** Hold multi-turn Q&A conversations across all accessible files or selected document comparisons using local `Qwen 3.5 4B`, receiving source/page citations, conflict warnings across agreements, and automatic refusal when evidence is missing.

### Who Uses `extract.ai`
- **Ordinary Employees:** Upload departmental documents, locate specific agreements or identifiers, and ask plain-English questions in `Ask AI` without needing to understand vectors, embeddings, or chunks.
- **Department Managers & Document Owners:** Manage immutable document versions (`v1`, `v2`, ...), set visibility tiers (`Company Internal`, `Department`, `Confidential`, `Restricted`), grant/revoke per-user or group permissions, and compare policy versions.
- **System Administrators & Read-Only Auditors:** Provision accounts, departments, and groups; inspect live 8-service infrastructure health; track background ingestion queues; and audit security events.

---

## 2. Key Features

### Core Implemented Capabilities
- **Enterprise Document Library (`My Documents`)**: Searchable, sortable, filterable document vault with upload guardrails (`20 MB` max default, magic-byte/MIME validation, decompression/PDF/pixel bomb checks), immutable version history (`v1`, `v2`, ...), `Preview`/`Open` primary actions, row context menu, and `legal_hold` deletion protection.
- **Multi-Format Ingestion & Scanned OCR**: Extracts structured segments across **PDF** (`PyMuPDF`), **Word** (`.docx` via `python-docx`), **plain text / CSV** (`Pandas`), **Excel** (`.xlsx` via `openpyxl`/`Pandas` preserving `sheet_name` and row ranges), and **images / scanned PDF pages** (`.png`, `.jpg`, `.jpeg`, `.webp`, `.tif`, `.tiff` via `Tesseract OCR`).
- **Structure-Aware Document Chunking**: Token-bounded splitting ([backend/app/services/chunking.py](backend/app/services/chunking.py)) preserving headings (`section_path`), Markdown table headers across chunk boundaries, spreadsheet sheet/row provenance, per-page OCR boundaries, and SHA-256 `content_hash` values for embedding reuse.
- **Local `BGE-M3` Embeddings & Caching**: Generates normalized `1024`-dimensional embeddings via local Ollama (`OllamaEmbeddingProvider`), reusing cached `EmbeddingRecord` vectors across versions when `(org_id, content_hash, embedding_model, embedding_version, dimensions)` match.
- **PostgreSQL 16 + `pgvector` HNSW & GIN FTS Indexing**: Stores chunks and embeddings natively inside PostgreSQL (`ix_embeddings_hnsw_cosine` and `ix_chunks_content_tsv`) with automatic active-version superseding.
- **Hybrid Semantic + Keyword Search (`RRF`)**: Reciprocal Rank Fusion (`k = 60`) merging semantic cosine similarity results (`pgvector`) with PostgreSQL English full-text search + exact code/identifier matching (`INV-2026-4091`, `CTR-2026-ALPHA-9`), gated by similarity thresholding (`RAG_MIN_SEMANTIC_SIMILARITY=0.42`) and score-margin pruning (`RAG_SCORE_MARGIN_DROP=0.14`).
- **Grounded Local Qwen RAG Chat (`Ask AI`)**: Uses local `Qwen 3.5 4B` in strict JSON structured mode over XML-escaped `<evidence>` blocks to synthesize multi-document answers, detect discrepancies across conflicting agreements (`conflicts_detected`), include clickable source and page citations, and reject unsupported questions (`grounded: false`).
- **Prompt-Injection Defense & Citation Validation**: Wraps retrieved chunks as untrusted document data inside `<evidence>` tags with strict grounding instructions and post-validates every model citation (`validate_and_ground_response`) against the actual retrieved UUIDs and page metadata.
- **Enterprise Authorization & Immediate Revocation**: Enforces tenant (`org_id`), department (`department_id`), classification tier, role RBAC (`system_admin`, `department_admin`, `document_manager`, `employee`, `read_only_auditor`), and explicit `document_access_policies` grants in SQL *before* candidate retrieval; reloads filter past conversation citations dynamically (`filter_citations_by_current_permissions`) on revocation.
- **Malware Quarantine Gate (`ClamAV`)**: Fail-closed TCP `INSTREAM` scanning against `clamd` (`quarantine_if_unavailable` default policy); infected or unscanned files are quarantined (`423 Locked`), blocked from extraction, search, preview, download, and reindexing.
- **Asynchronous Background Pipeline**: Redis broker + Celery worker (`app.workers.ingest_document_version`) with persistent PostgreSQL `ingestion_jobs` tracking and live UI progress polling (`/api/v1/ingestion/{job_id}`).
- **Persistent Multi-Turn Conversations**: Saves conversations and scoped document filters (`scope_document_ids`) in PostgreSQL across page refreshes and logins; auto-prunes deleted documents.
- **Supporting Utilities (`Extracted Data` & Tabular Analytics)**: Extracts structured entities (names, emails, phones, addresses, dates, currency amounts, identifiers, headings, links), inspects full/OCR text, exports formula-safe **CSV**, **JSON**, and **TXT**, and includes authenticated Pandas + `sqlglot` AST-validated read-only DuckDB analytics (`/api/v1/analytics/dataset`).

### Optional or Currently Disabled Features
- **Cross-Encoder Reranker (`RAG_RERANKER_ENABLED=false`)**: Architecture supports `CrossEncoderRerankerProvider` (`BAAI/bge-reranker-v2-m3`), but **disabled by default** in all active local configs; search currently uses the Hybrid RRF baseline and surfaces `reranker_active: false` transparently.
- **External AI Egress (`ALLOW_EXTERNAL_AI=false`)**: Hard-blocked by default via config validator (`_enforce_security_invariants`), ensuring local-only inference unless explicitly enabled with security review.
- **S3 Object Storage (`STORAGE_BACKEND=local`)**: `boto3` S3 storage adapter exists as a configurable backend option; local runs store encrypted/private files on disk with `0700` directory / `0600` file permissions outside static paths.

---

## 3. Why RAG Instead of a Normal LLM?

| Evaluation Dimension | Normal Standalone LLM / Public Chatbot | `extract.ai` Enterprise RAG |
|---|---|---|
| **Access to private company documents** | None unless manually copy-pasted per prompt | Indexed natively inside private PostgreSQL + local file storage |
| **Search across multiple documents** | Limited to prompt window length | Searches across accessible contracts, PDFs, DOCX, and spreadsheets |
| **Up-to-date document information** | Frozen at model training cutoff | Live ingestion pipeline indexes new versions (`v2`, `v3`, ...) and supersedes old versions |
| **Source citations** | No verifiable internal document or page links | Clickable source cards citing filename, version, page/sheet/row, and snippet |
| **Permission-aware retrieval** | Single shared context or zero org/ACL boundaries | Org, department, classification, and `document_access_policies` enforced in SQL before retrieval |
| **Document version awareness** | Unaware of internal document revisions | Only active `current_version_id` is retrieved; reindex failures preserve prior good versions |
| **Evidence-based answers & conflict detection** | Blends training priors silently | Grounded on `<evidence>` excerpts; flags multi-document conflicts (`conflicts_detected`) |
| **Unsupported-answer rejection** | Frequently guesses when context lacks answers | Explicitly refuses (`grounded: false`, empty citations) when evidence is absent or unauthorized |

> **Important Note on Accuracy:** Grounded RAG, strict citation verification, and similarity thresholding substantially reduce unverified answers compared to an ungrounded LLM, **but do not guarantee zero hallucinations** in every phrasing edge case. Users should click the numbered source citations to inspect the underlying passage and original file directly.

---

## 4. How It Works

```mermaid
flowchart TB
    subgraph ING["Document Ingestion Pipeline (Async via Celery & Redis)"]
        A1["Company Documents (PDF, DOCX, TXT, CSV, XLSX, Images)"] --> A2["POST /api/v1/documents Upload Guardrails (20 MB, MIME, Bomb Checks)"]
        A2 --> A3["ClamAV Fail-Closed Scan"]
        A3 -->|Infected or Unavailable| A3Q["Quarantined in Private Storage (HTTP 423 Blocked)"]
        A3 -->|Verified Clean| A4["Extraction & Tesseract OCR (Text, Tables, Sheets, Pages)"]
        A4 --> A5["Document Cleaning & Structured Segments"]
        A5 --> A6["Structure-Aware Chunking + SHA-256 content_hash"]
        A6 --> A7["Local BGE-M3 Embeddings via Ollama (1024-d, Cached Reuse)"]
        A7 --> A8["PostgreSQL 16 + pgvector (HNSW Index)"]
        A6 --> A9["PostgreSQL GIN Full-Text Index (tsvector + Exact Identifiers)"]
    end

    subgraph QA["Permission-First Question-Answering Pipeline"]
        Q1["Employee Question"] --> Q2["Session Cookie + X-CSRF-Token Authentication"]
        Q2 --> Q3["SQL ACL & Tenant Filtering (Org, Dept, Classification, Policies, Clean Active Version Only)"]
        Q3 --> Q4["Query Processing (Natural Language & Identifier Parsing)"]
        Q4 --> Q5["Semantic Retrieval (pgvector HNSW)"]
        Q4 --> Q6["Keyword Retrieval (GIN FTS + Code Match)"]
        Q5 --> Q7["Hybrid RRF Fusion (k=60 + Threshold/Margin Gating)"]
        Q6 --> Q7
        Q7 --> Q8["Optional Reranking (Currently Disabled -> Hybrid RRF Baseline)"]
        Q8 --> Q9["Authorized Top-K <evidence> Context Selection"]
        Q9 --> Q10["Local Qwen 3.5 4B LLM via Ollama (ALLOW_EXTERNAL_AI=false)"]
        Q10 --> Q11["Citation & Schema Validator (Rejects Fabricated IDs/Pages)"]
        Q11 --> Q12["Grounded Answer + Clickable Page Citations / Refusal + Audit Log"]
    end
```

Security and authorization predicates execute **inside SQL (`_build_authorized_chunk_predicates`) before vector or full-text candidate scoring occurs**. Unauthorized, confidential-without-grant, superseded, deleted, or quarantined documents never enter retrieval context or reach `Qwen 3.5 4B`.

---

## 5. Technology Stack

| Layer | Technologies Used (Verified from Repository) |
|---|---|
| **Frontend** | React `19.3.0`, TypeScript (`~7.0.2`), Vite `8.3.4`, `lucide-react`, client fallback parsers (`pdfjs-dist`, `mammoth`, `tesseract.js` in Vitest/unit helpers) |
| **Backend API** | Python `3.12`, FastAPI `>=0.115`, Pydantic v2 (`pydantic-settings`), SQLAlchemy `2.0`, Alembic (`0003_user_preferences`), `structlog`, `httpx` |
| **Local AI Inference** | Ollama (`0.34.2` loopback `127.0.0.1:11434`), `bge-m3` (`1024`-dim embeddings), `qwen3.5:4b` (structured JSON grounded generation); cross-encoder reranker (`RAG_RERANKER_ENABLED=false`) uses Hybrid RRF baseline |
| **Retrieval & Database** | PostgreSQL `16`, `pgvector` `0.8.7` (`HNSW` cosine index `ix_embeddings_hnsw_cosine`), PostgreSQL Full-Text Search (`GIN` `tsvector` index `ix_chunks_content_tsv`), Reciprocal Rank Fusion (`k=60`) |
| **Extraction & OCR** | `PyMuPDF` (`fitz`), `python-docx`, `openpyxl`, `Pandas`, `pytesseract` / native `Tesseract OCR`, `DuckDB` + `sqlglot` AST validator (tabular analytics) |
| **Workers & Security Infrastructure** | Redis, Celery (`5.4+`), ClamAV (`clamd` TCP `127.0.0.1:3310`), Argon2id (`argon2-cffi`), `defusedxml`, `filetype`, private local storage (`0700`/`0600`) |
| **Development Environment** | Native macOS Homebrew services (PostgreSQL 16, Redis, ClamAV, Tesseract, Ollama); optional `docker-compose.yml` for Linux/container environments |

---

## 6. Screenshots

No UI screenshot assets (`docs/images/*` or workspace application screenshots) are currently committed in this repository (the image files under `frontend/public/` are visual backdrop/avatar assets only).

When adding screenshots in future documentation updates, place verified captures under `docs/images/` (for example `docs/images/dashboard.png`, `docs/images/find-documents.png`, `docs/images/ask-ai.png`) and embed them cleanly here.

---

## 7. Evaluation and Benchmarking

Detailed methodology and evaluation implementation live in [backend/app/services/evaluation.py](backend/app/services/evaluation.py), [backend/tests/test_rag_evaluation.py](backend/tests/test_rag_evaluation.py), [backend/tests/test_real_ollama_rag_e2e.py](backend/tests/test_real_ollama_rag_e2e.py), [backend/tests/test_synthetic_three_doc_rag_demo.py](backend/tests/test_synthetic_three_doc_rag_demo.py), and [docs/RAG_EVALUATION.md](docs/RAG_EVALUATION.md).

> **Evaluation Scope Notice:** All metrics below were measured on a **small synthetic 11-query evaluation dataset across 10 multi-format test documents** (exact codes, conceptual paraphrases, conflicting SLAs, version superseding, XLSX tables, raster OCR page 2, multilingual UTF-8, prompt injection, out-of-scope refusal, and unauthorized confidential blocking) running on local Apple Silicon M3 hardware inside isolated rolled-back transactions. They validate correctness and isolation of the pipeline rather than representing a universal accuracy benchmark on a large enterprise production corpus.

### Run 1 — Tuned 11-Query Retrieval Evaluation (`bge-m3` + PG16 `pgvector` HNSW & GIN FTS)

Recorded after similarity threshold (`0.42`) and score-margin (`0.14`) gating against live PostgreSQL 16 + `pgvector` 0.8.7:

| Retrieval Mode | Recall@5 | Precision@5 | MRR | nDCG@5 | Unauthorized Leaks | Mean Retrieval Latency | p95 Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Semantic (`bge-m3` + HNSW)** | `1.0000` | `0.9259` | `1.0000` | `1.0000` | `0` | `43.14 ms` | `51.27 ms` |
| **Keyword (`GIN FTS + Code Boost`)** | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `0` | `6.12 ms` | `12.36 ms` |
| **Hybrid (`RRF k=60`, Default)** | `1.0000` | `0.9259` | `1.0000` | `1.0000` | `0` | **`47.31 ms`** | `56.46 ms` |

### Run 2 — Independent Natural-Question End-to-End Evaluation (`bge-m3` + `qwen3.5:4b`)

| Metric | Measured Result |
|---|---|
| **Recall@5** | `1.0000` |
| **Precision@5** | `0.8889` |
| **MRR** | `1.0000` |
| **nDCG@5** | `1.0000` |
| **Citation Accuracy** | `10 / 10` (`100%`) |
| **Answerable Grounded Questions** | `9 / 9` (`100%`) |
| **No-Answer Rejection Accuracy** | `2 / 2` (`100%`) |
| **Unauthorized Leaks** | `0` |
| **Mean Retrieval Latency** | `45.11 ms` (`p95: 50.28 ms`; embedding: `32.87 ms`) |
| **Generation Latency (`qwen3.5:4b`)** | Mean `17.06 s`, `p95: 33.20 s` (Apple M3 local inference) |

### Latest Observed Automated Test Suite Verification

Re-executed locally across all live services after the final Classic Enterprise RAG refinement (`2026-12-04`):
- **Backend (`pytest -v -rs`)**: **`68 passed, 0 failed, 0 skipped`** (`317.16s`, including all Stage 1/2 security checks, live PostgreSQL/Redis/ClamAV/Ollama E2E, `test_ux_support_apis.py`, and `test_synthetic_three_doc_rag_demo.py`; expanded from the earlier 64-test Stage 2 baseline).
- **Frontend (`vitest run`)**: **`8 passed, 0 failed`** across **`2` test files** (`src/test/security.test.ts`: `3/3`, `src/test/App.test.tsx`: `5/5`, expanded from the earlier 6-test Stage 2 baseline).
- **TypeScript (`./node_modules/.bin/tsc --noEmit`)**: **Passed** (`exit 0`).
- **Frontend Production Build (`tsc -b && vite build`)**: **Passed** (`dist/index.html` `0.60 kB`, CSS `36.02 kB`, JS `362.71 kB`).

---

## 8. Security Architecture

Security controls are detailed in [docs/SECURITY.md](docs/SECURITY.md), [docs/RAG_SECURITY.md](docs/RAG_SECURITY.md), and [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md):

- **Password & Session Hardening:** Argon2id password hashing (`argon2-cffi`), cryptographic opaque session tokens stored in `HttpOnly` cookies (`de_session`), server-side session revocation (`UserSession`), configurable TTL (`SESSION_TTL_MINUTES=480`), per-window login rate limits, account lockout, and single-use reset tokens.
- **CSRF Protection:** Synchronizer/cookie double-submit validation (`de_csrf` cookie + `X-CSRF-Token` header) enforced on state-changing routes and RAG search/chat endpoints.
- **Role-Based Access Control (RBAC):** Five roles (`system_admin`, `department_admin`, `document_manager`, `employee`, `read_only_auditor`) enforced at dependency and repository layers.
- **Organization, Department & Document-Level Isolation:** Strict `org_id` multi-tenant boundary plus classification rules (`public_internal` / Company Internal, `department`, `confidential`, `restricted`) and explicit per-user/department/group/org grants (`document_access_policies`).
- **Authorization Inside Retrieval SQL:** Permission clauses run inside PostgreSQL *before* HNSW vector or GIN text ranking, preventing confidential documents or cross-tenant passages from entering the LLM context window.
- **Immediate Permission Revocation:** Revoking an access grant takes effect immediately on the next search/chat/download and dynamically redacts historical citations in `GET /api/v1/conversations/{id}` (`accessible: false`, `document_id: null`).
- **Fail-Closed ClamAV Malware Gate:** `MALWARE_SCAN_POLICY=quarantine_if_unavailable` puts unscanned or infected uploads into `quarantined` status (`HTTP 423`), excluding them from ingestion, `/reindex`, previews, downloads, and SQL retrieval.
- **Private Document Storage:** Uploads are stored outside public web directories under UUID paths with owner-only `0700` directories and `0600` file modes (never served directly by Nginx/Vite).
- **Prompt-Injection Defense & Citation Verification:** Retrieved chunks are XML-escaped inside `<evidence ...>[UNTRUSTED DOCUMENT EXCERPT]...</evidence>` delimiters, paired with system instructions forbidding execution of embedded instructions and strict post-validation verifying every citation ID and page range.
- **External AI Disabled by Default:** `ALLOW_EXTERNAL_AI=false` blocks non-loopback `OLLAMA_BASE_URL` hosts at startup validation (`Settings`).
- **Defensive Response Headers & Structured Audit Logs:** Attaches `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and `Cache-Control: no-store` while logging security events (`audit_logs`) without sensitive tokens or passwords.

---

## 9. Application Usage Guide

Designed for ordinary employees without needing vector, chunking, or RAG knowledge:

| Workspace Section | Purpose & Everyday Examples |
|---|---|
| **Dashboard** | Shows live counts (`Total Accessible`, `Indexed & Searchable`, `Being Processed`, `Failed Jobs`, conditional `Quarantined`), prominent **`Upload Documents`** and **`Ask AI a Question`** starting actions, recent documents, and reopenable conversations. |
| **My Documents** | Central document vault. Upload PDF/DOCX/TXT/CSV/XLSX/images, filter by department/category/classification/format/status/date, sort columns, click **`Preview`** or **`Open`**, or open the **`...` row menu** (or right-click) for `Download Original`, `Extracted Data`, `Versions`, `Reindex`, `Manage Access`, and `Delete Permanently`. |
| **Find Documents** | Enter everyday questions (`"Find the ABC vendor agreement"`) or exact identifiers (`"INV-2026-4091"`). Uses **Hybrid Search** by default with relevant snippets and page/sheet labels. Open **Advanced Search & Filters** to filter by classification/department/document, switch to **Semantic** or **Keyword** modes, or toggle admin diagnostics (admin roles only). |
| **Ask AI** | Ask questions across **All accessible company documents**, narrow down to one file, or select multiple agreements under **Search Options -> Compare Specific Files**. Example: *"Compare termination notice days between the vendor agreement and security addendum."* Click numbered `[1]` source cards under answers to verify original pages, or reopen threads later. |
| **Extracted Data** | Supporting inspection view for reviewing detected contacts/dates/amounts/identifiers (`Structured Information`) and full/OCR text (`Extracted Text`), plus safe **CSV**, **JSON**, and **TXT** downloads. |
| **Administration** | Visible only to `system_admin`, `department_admin`, and `read_only_auditor`. Displays live 8-service health (`Operational`, `Degraded`, `Unavailable`, `Not configured`), user & role management, departments & groups, background processing queue, and audit logs. |
| **Help & Getting Started** | Searchable how-to articles, classification rules, FAQs, troubleshooting, and a reopenable 5-step interactive tour (`onboarding_completed` saved in user PostgreSQL preferences). |

---

## 10. Local Installation and Setup

Complete step-by-step guides live in:
- [docs/LOCAL_MACOS_SETUP.md](docs/LOCAL_MACOS_SETUP.md) — Native macOS (Homebrew PostgreSQL 16 + `pgvector`, Redis, ClamAV, Tesseract OCR, Python 3.12 via `uv`, frontend via Node 22)
- [docs/LOCAL_AI_SETUP.md](docs/LOCAL_AI_SETUP.md) — Pulling and verifying local Ollama `bge-m3` and `qwen3.5:4b` models cleanly on `127.0.0.1:11434`
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Docker Compose optional setup (`docker-compose.yml`), production hardening checklist, and backup commands

### Native macOS Summary (Recommended Development Setup)

Keep PostgreSQL 16 (`127.0.0.1:5432`), Redis (`127.0.0.1:6379`), ClamAV (`127.0.0.1:3310`), and Ollama (`127.0.0.1:11434`) bound strictly to loopback — never expose local development services on public network interfaces.

1. **Install/Start Native Infrastructure**:
   ```bash
   brew services start postgresql@16
   brew services start redis
   ollama pull bge-m3 && ollama pull qwen3.5:4b
   ```
   Ensure the `vector` extension is enabled inside `data_extractor` and create role `data_extractor_app` as shown in [docs/LOCAL_MACOS_SETUP.md](docs/LOCAL_MACOS_SETUP.md).

2. **Backend Setup & Migration**:
   ```bash
   cd backend
   uv venv --python 3.12 .venv
   uv pip sync --python .venv/bin/python requirements-dev.lock
   cp -n .env.macos.example .env && chmod 600 .env   # edit SECRET_KEY & local DB credentials locally
   ./.venv/bin/python -m alembic upgrade head
   ./.venv/bin/python -m app.cli bootstrap-admin \
     --org-name "Local Development" --org-slug "local-development" \
     --dept-code "ADMIN" --dept-name "Administration" --email "admin@example.local"
   ```

3. **Frontend Dependencies**:
   ```bash
   cd ../frontend
   npm ci
   ```

4. **Start Services (Separate Shells / Background Daemons)**:
   ```bash
   # 1. ClamAV malware scanner
   /opt/homebrew/opt/clamav/sbin/clamd --config-file=/opt/homebrew/etc/clamav/clamd.conf
   # 2. Local Ollama inference
   OLLAMA_HOST=127.0.0.1:11434 ollama serve
   # 3. Celery worker
   cd backend && ./.venv/bin/celery -A app.workers.celery_app worker --loglevel=info --concurrency=2
   # 4. FastAPI server
   cd backend && ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
   # 5. Vite frontend server
   cd frontend && ./node_modules/.bin/vite --host 127.0.0.1 --port 5173
   ```

---

## 11. Environment Variables

Templates live in [.env.example](.env.example), [backend/.env.example](backend/.env.example), and [backend/.env.macos.example](backend/.env.macos.example). Validated configuration definitions are in [backend/app/core/config.py](backend/app/core/config.py).

- **Never commit `.env` or `backend/.env`** to Git, and keep `SECRET_KEY`, `DATABASE_URL` passwords, and external keys private.
- **`ALLOW_EXTERNAL_AI` defaults to `false`**; non-local AI endpoints fail configuration validation unless explicitly enabled.
- **Local Ollama models (`bge-m3`, `qwen3.5:4b`) must be pulled locally** before indexing embeddings or running `Ask AI`.

| Variable | Example Placeholder | Description |
|---|---|---|
| `APP_ENV` | `development` | `development \| test \| staging \| production` (enforces hardened invariants in staging/production) |
| `SECRET_KEY` | `replace-with-local-random-32-plus-char-secret` | Session signing secret (minimum 32 random bytes) |
| `DATABASE_URL` | `postgresql+psycopg://data_extractor_app:<LOCAL_DB_PASSWORD>@127.0.0.1:5432/data_extractor` | Primary PostgreSQL 16 + `pgvector` DSN |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Celery broker/result backend & rate limiter |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Explicit comma-separated allowed origins (`*` rejected) |
| `SESSION_COOKIE_SECURE` | `false` | Must be `true` under HTTPS in staging/production |
| `STORAGE_BACKEND` | `local` | `local` (`data/private_storage`) or `s3` |
| `MALWARE_SCAN_POLICY` | `quarantine_if_unavailable` | `quarantine_if_unavailable \| clamav \| dev_skip` (`dev_skip` blocked in staging/prod) |
| `CLAMAV_HOST` / `CLAMAV_PORT` | `127.0.0.1` / `3310` | Loopback `clamd` endpoint |
| `AI_PROVIDER` | `ollama` | `ollama \| none \| external_openai` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `OLLAMA_EMBEDDING_MODEL` | `bge-m3` | Embedding model (`EMBEDDING_DIMENSIONS=1024`) |
| `OLLAMA_CHAT_MODEL` | `qwen3.5:4b` | Grounded chat model (`OLLAMA_CHAT_THINKING=false`) |
| `ALLOW_EXTERNAL_AI` | `false` | Blocks external AI URLs by default |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` | `700` / `100` | Token-bounded structural chunk sizes |
| `RAG_MIN_SEMANTIC_SIMILARITY` / `RAG_SCORE_MARGIN_DROP` | `0.42` / `0.14` | Semantic gating & score margin thresholds |
| `RAG_RERANKER_ENABLED` | `false` | Optional local cross-encoder toggle (off by default) |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` (local) / `https://api.yourdomain.com` (prod) | Frontend API base URL; leave empty on remote origins to avoid `localhost` calls |

---

## 12. Repository Structure

```text
data-extractor-ai/
├── backend/
│   ├── alembic/versions/          # Schema migrations (0001 initial, 0002 rag chunk hash/dept, 0003 preferences)
│   ├── app/
│   │   ├── api/
│   │   │   ├── deps.py            # Session, CSRF, RBAC, and authorization FastAPI dependencies
│   │   │   ├── legacy.py          # Authenticated compatibility endpoints (/api/extract, /api/export/*)
│   │   │   └── v1/                # auth, documents, ingestion, rag, analytics, admin, health routers
│   │   ├── core/                  # config, exceptions, logging, security headers middleware, rate limiter, Argon2id
│   │   ├── db/                    # SQLAlchemy base & PostgreSQL session setup
│   │   ├── models/                # auth, document, ingestion (chunks/embeddings), conversation, audit models
│   │   ├── repositories/          # SQL-first ACL & document queries (document_repo.py)
│   │   ├── schemas/               # Pydantic request/response contracts (auth, documents, rag)
│   │   ├── services/              # extraction, chunking, indexing, retrieval, rag_service, evaluation, ai_providers, malware, storage, analytics
│   │   ├── workers/               # celery_app.py & ingestion_tasks.py
│   │   └── cli.py                 # CLI commands (bootstrap-admin, etc.)
│   ├── tests/                     # 68 pytest specs including live PG16/Ollama E2E & synthetic 3-doc RAG demo
│   ├── pyproject.toml
│   └── requirements-dev.lock
├── frontend/
│   ├── public/                    # Static public assets
│   ├── src/
│   │   ├── api/client.ts          # Typed cookie/CSRF API client
│   │   ├── components/            # DashboardHome, DocumentLibrary, FindDocuments, AskAiWorkspace, ExtractedDataView, UploadPanelModal, AdminConsole, HelpCenter, EnterpriseUi
│   │   ├── constants/productCopy.ts # Plain-language statuses, classifications, search hints, help content
│   │   ├── utils/                 # Safe URL sanitization & formula-safe CSV export helpers
│   │   ├── test/                  # Vitest DOM & security tests
│   │   ├── App.tsx
│   │   └── styles.css
│   ├── package.json
│   └── vercel.json
├── docs/                          # Architecture, RAG retrieval/security/eval, API, local macOS & AI runbooks
├── .github/workflows/ci.yml       # PostgreSQL 16 + pgvector + Redis backend & Vitest frontend CI
├── docker-compose.yml             # Optional containerized deployment stack
├── vercel.json                    # Root Vercel Vite build configuration
├── LICENSE                        # MIT License
└── README.md
```

---

## 13. API Documentation

Interactive OpenAPI specifications are served dynamically when the FastAPI backend is running:
- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`
- Full Endpoint Reference: [docs/API.md](docs/API.md)

| Category | Key Implemented Routes (`/api/v1`) |
|---|---|
| **Authentication** | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `GET\|PATCH /auth/preferences`, `POST /auth/password-reset/request`, `POST /auth/password-reset/confirm` |
| **Documents** | `POST /documents`, `GET /documents`, `GET /documents/stats`, `GET /documents/principals`, `GET\|DELETE /documents/{doc_id}`, `GET\|POST /documents/{doc_id}/versions`, `GET /documents/{doc_id}/download`, `GET\|POST /documents/{doc_id}/policies`, `DELETE /documents/{doc_id}/policies/{policy_id}`, `POST /documents/{doc_id}/reindex` |
| **Ingestion** | `GET /ingestion/{job_id}` |
| **Search** | `POST /search` (`hybrid \| semantic \| keyword`), `GET /search/history` |
| **Chat & Conversations** | `POST /chat`, `GET\|POST /conversations`, `GET\|DELETE /conversations/{conversation_id}` |
| **Administration** | `GET /admin/overview`, `GET\|POST /admin/users`, `GET\|POST /admin/departments`, `GET\|POST /admin/groups`, `POST /admin/groups/{group_id}/members/{user_id}`, `GET /admin/jobs`, `GET /admin/audit-logs` |
| **Analytics & Health** | `GET /analytics/health`, `POST /analytics/dataset`, `GET /health/live`, `GET /health`, `GET /health/ready` |

Legacy bridge routes under `/api` (`/api/health`, `/api/extract`, `/api/export/json`, `/api/export/csv`, `/api/analytics/health`, `/api/analyze`) remain authenticated by default (`ALLOW_ANONYMOUS_LEGACY_EXTRACT=false`).

---

## 14. Current Project Status and Limitations

- **Verified Working Locally:** Full PostgreSQL 16 + `pgvector` HNSW & GIN FTS pipeline, real `BGE-M3` (`1024-d`) embeddings, real `Qwen 3.5 4B` grounded generation, ClamAV fail-closed malware scanning, Tesseract OCR, Celery background ingestion, multi-turn conversation persistence, dynamic permission revocation, all 68 backend pytest tests, and all 8 Vitest + Vite production build checks pass.
- **Cross-Encoder Reranking Disabled:** `RAG_RERANKER_ENABLED` is `false` by default; search uses the tuned Hybrid Reciprocal Rank Fusion baseline.
- **Interactive Chrome Walkthrough Pending:** Automated Chrome DevTools browser driving (`list_pages`) could not attach locally because Google Chrome remote debugging (`chrome://inspect/#remote-debugging` / `DevToolsActivePort`) was not active; UI behavior was verified via Vitest DOM specs and live Vite/FastAPI health verification rather than an interactive automated Chrome walkthrough.
- **Pending Production Validation:** Large-scale real enterprise corpus benchmarking and hosted production cloud backend provisioning remain outside current local verification.

---

## 15. Deployment and Vercel

### Verified Vercel Configuration & Deployment Status
- Repository build configuration files exist at [vercel.json](vercel.json) (`buildCommand: "cd frontend && npm install && npm run build"`, `outputDirectory: "frontend/dist"`, `framework: "vite"`, SPA rewrite `/((?!api/).*) -> /index.html` so missing `/api/*` requests never masquerade as `200 OK` HTML) and [frontend/vercel.json](frontend/vercel.json).
- Vercel Git integration links [Mahesh-011-vk/DATA-EXTRACTOR](https://github.com/Mahesh-011-vk/DATA-EXTRACTOR) (`main` branch) to project `viratmahesh11-9232s-projects/frontend` (`Root Directory: .`, Node `24.x`).
- **Verified Frontend Production URL (Static UI Preview):** https://frontend-delta-one-29.vercel.app (project alias `https://frontend-viratmahesh11-9232s-projects.vercel.app`; deployed and verified live on `2026-12-04`, HTTP `200` on HTML, JS/CSS bundles, and SPA routes).
- **Production Backend Status:** **Pending Backend Hosting.** No public HTTPS backend URL (`VITE_API_BASE_URL`) is currently configured on Vercel.

### Important Architectural Note About Vercel Hosting
- Vercel hosts only the static React + Vite frontend bundle. Because `extract.ai`'s RAG engine relies on **Python 3.12** ([backend/Dockerfile](backend/Dockerfile)), **PostgreSQL 16 + `pgvector`**, **Redis**, **Celery workers**, **ClamAV**, **Tesseract OCR**, private storage, and **Ollama (`bge-m3` + `qwen3.5:4b`)**, **do not link `backend/` as a Vercel Serverless project**—host the backend via [backend/Dockerfile](backend/Dockerfile) / [docker-compose.yml](docker-compose.yml) on a container/VM platform instead.
- In [frontend/src/api/client.ts](frontend/src/api/client.ts), non-loopback origins intentionally default `API_BASE` to `""` and `checkApiHealth()` verifies strict JSON `{ "status": "ok" }`, while `vercel.json` excludes `/api/*` from the SPA `/index.html` rewrite. Without `VITE_API_BASE_URL` pointing to an approved HTTPS backend, the Vercel site renders cleanly as a **static frontend preview (`API Offline`)** until hosted backend infrastructure is connected.

### How to Connect an Approved Production Backend to Vercel Later
1. Deploy the FastAPI backend, Celery worker, Redis, ClamAV, PostgreSQL 16 + `pgvector`, private S3 storage, and approved Ollama/model host on secure HTTPS infrastructure following the hardening checklist in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (`APP_ENV=production`, strong `SECRET_KEY`, `SESSION_COOKIE_SECURE=true`, `CORS_ORIGINS=https://<your-vercel-domain>`).
2. In Vercel Project Settings -> **Environment Variables**, configure `VITE_API_BASE_URL=https://<your-approved-production-api-domain>` cleanly before triggering a frontend rebuild (never use `http://127.0.0.1` or `http://localhost`).
3. Verify the deployed frontend build cleanly (`cd frontend && npm run build`) and confirm login cookies + CSRF headers function across the configured TLS origin (`SameSite` / CORS policy).

---

## 16. Roadmap

All items below represent planned future improvements and are **not yet enabled or completed**:

- Enable and benchmark local cross-encoder reranking (`BAAI/bge-reranker-v2-m3`) once hardware latency targets allow.
- Run retrieval and generation evaluations against a larger anonymized multi-thousand-document company corpus.
- Provision hardened production cloud deployment (managed PostgreSQL + `pgvector`, encrypted S3 storage, TLS reverse proxy, and dedicated inference nodes).
- Add enterprise Single Sign-On (SAML 2.0 / OIDC) alongside existing local Argon2id authentication.
- Expand document connectors (SharePoint, Google Drive, S3 sync buckets) while retaining fail-closed malware and ACL controls.
- Add administrative operational metrics dashboards (latency histograms, index coverage, query volume) and enhanced side-by-side clause diff views for document comparisons.

---

## 17. License and Contribution

This project is licensed under the **MIT License** — see [LICENSE](LICENSE).

### Contributing
1. Fork [Mahesh-011-vk/DATA-EXTRACTOR](https://github.com/Mahesh-011-vk/DATA-EXTRACTOR) and create a feature branch off `main`.
2. Keep security invariants intact: never commit `.env` files, real secrets, or confidential company records, and keep external AI egress disabled by default (`ALLOW_EXTERNAL_AI=false`).
3. Run both backend and frontend test suites before submitting a pull request:
   ```bash
   cd backend && ./.venv/bin/python -m pytest -v -rs
   cd frontend && ./node_modules/.bin/tsc --noEmit && npm test && npm run build
   ```
