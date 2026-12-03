# Enterprise RAG Architecture

The DATA-EXTRACTOR application implements an enterprise-grade, permission-enforced Retrieval-Augmented Generation (RAG) system built natively into the modular FastAPI + PostgreSQL 16 (`pgvector`) + Celery + React architecture.

## End-to-End Pipeline

```text
Authorized Upload ─▶ Upload Guard ─▶ ClamAV Scan
                                         │
              ┌─────── infected/error ───┤─── clean ────┐
              ▼                                         ▼
    Quarantined (423, no index)          IngestionJob + Celery Worker
                                                        │
                        ┌───────────────────────────────┼──────────────────────────────┐
                        ▼                               ▼                              ▼
            1. Structure Extraction        2. Boundary-Aware Chunking     3. Incremental Embedding
         (PyMuPDF + Page Tesseract OCR,      (page/heading/table/sheet        (SHA-256 content_hash
          python-docx, Pandas CSV/XLSX)       header replication + overlap)    reuse + Ollama bge-m3)
                                                        │
                                                        ▼
                                     PostgreSQL 16 Storage (`0002` head)
                             `document_chunks` (GIN `content_tsv`)
                           + `embedding_records` (`VECTOR(1024)` HNSW)
```

## Query & Grounded Answer Flow

```text
User Query (Cookie Session + CSRF + Rate Limit)
   │
   ▼
SQL-First Authorization (`DocumentRepository.build_read_acl_clause(actor)`)
   │  Enforces org, dept, confidential owner, group/user policies,
   │  `status = 'active'`, `malware_scan_status = 'clean'`,
   │  `processing_status = 'indexed'`, `id = current_version_id`
   ├──▶ pgvector HNSW Cosine (`embedding <=> query_vec`)
   └──▶ PostgreSQL GIN FTS (`websearch_to_tsquery` + `ts_rank_cd`) + Exact Identifier Boost
   │
   ▼
Reciprocal Rank Fusion (RRF, k=60) ──▶ Optional CrossEncoder Reranker (Fail-Open Baseline)
   │
   ▼
Prompt-Injection-Defended Context Assembly (`<evidence>` Untrusted Blocks)
   │
   ▼
Local Ollama Chat (`qwen3.5:4b` JSON Mode) ──▶ Citation Grounding Validator
   │  Rejects fabricated `chunk_id`, mismatched `document_id`/`page_start`,
   │  uncited `grounded=true` responses, or malformed JSON.
   ▼
Persist User/Assistant Messages + Audited Metadata (`conversations`, `chat_messages`, `audit_logs`)
```

## Key Architectural Modules

- [backend/app/services/extraction.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/extraction.py) — Structure-aware extraction (`extract_structured_segments`) capturing headings, paragraphs, bordered PDF/DOCX tables, XLSX `sheet_name`/row ranges, and per-page Tesseract OCR fallback (`ocr_page`).
- [backend/app/services/chunking.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/chunking.py) — Token-bounded chunker (`chunk_structured_segments`) preserving table headers across splits, preventing mixed-page `table`/`ocr_page` merges, and computing normalized `content_hash` values.
- [backend/app/services/ai_providers.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/ai_providers.py) — Abstract `EmbeddingProvider`, `LLMProvider`, and `RerankerProvider` backed by `OllamaEmbeddingProvider` (1024 dimensions), `OllamaChatProvider`, and fail-open `NoOpRerankerProvider`/`CrossEncoderRerankerProvider`.
- [backend/app/services/indexing.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/indexing.py) — Resumable, idempotent ingestion state machine (`run_ingestion_job`) reusing cached chunk embeddings by `(org_id, content_hash, embedding_model)` and preserving prior indexed versions if reindexing fails.
- [backend/app/workers/ingestion_tasks.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/workers/ingestion_tasks.py) — Celery task `app.workers.ingest_document_version`.
- [backend/app/services/retrieval.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/retrieval.py) — Authorized semantic, keyword, and RRF hybrid search (`execute_authorized_search`).
- [backend/app/services/rag_service.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/rag_service.py) — Untrusted `<evidence>` prompting, strict citation verification (`validate_and_ground_response`), conversation history management, and dynamic ACL redaction on load.
- [frontend/src/components/FindDocuments.tsx](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/src/components/FindDocuments.tsx), [frontend/src/components/AskAiWorkspace.tsx](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/src/components/AskAiWorkspace.tsx), [frontend/src/components/DocumentLibrary.tsx](file:///Users/maheshs/Downloads/data-extractor-ai/frontend/src/components/DocumentLibrary.tsx) — Employee-friendly AI search, multi-turn Q&A with clickable citations, and RBAC document library UI.
