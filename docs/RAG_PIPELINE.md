# RAG Pipeline Specification

> **Implementation Status:** The complete RAG ingestion, chunking, incremental Ollama embedding (`bge-m3`), PostgreSQL 16 `pgvector` + GIN FTS hybrid retrieval, grounded chat synthesis (`qwen3.5:4b`), citation verification, evaluation framework, and React search/chat UI are implemented and verified end-to-end against native macOS services (see [docs/LOCAL_AI_SETUP.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/LOCAL_AI_SETUP.md) and [test_real_ollama_rag_e2e.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/tests/test_real_ollama_rag_e2e.py)).

## Implemented Pipeline Stages

1. **Structure-Aware Extraction & Chunking** ([extraction.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/extraction.py), [chunking.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/chunking.py)):
   - Preserves headings (`section_path`), PDF/DOCX pages (`page_start..page_end`), Markdown table headers across splits, XLSX/CSV `sheet_name` and `row_start..row_end`, and per-page Tesseract OCR fallback (`ocr_page`).
   - Enforces structural breaks between tables, scanned OCR pages, sheets, and headings while keeping bounded overlap on prose chunks and normalized `content_hash` digests.
2. **Incremental Indexing & Local Ollama Embeddings** ([indexing.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/indexing.py), [ai_providers.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/ai_providers.py)):
   - Dispatches `app.workers.ingest_document_version` via Celery (`ingest_document_version_task`) for malware-clean uploads and `/api/v1/documents/{doc_id}/reindex`.
   - Reuses existing `EmbeddingRecord` vectors matching `(org_id, content_hash, embedding_model, embedding_version, dimensions=1024)` and preserves prior indexed state if a forced reindex fails.
3. **Permission-First Hybrid Retrieval & Grounded Chat** ([retrieval.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/retrieval.py), [rag_service.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/rag_service.py)):
   - Detailed in [docs/RAG_ARCHITECTURE.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/RAG_ARCHITECTURE.md), [docs/RAG_RETRIEVAL.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/RAG_RETRIEVAL.md), [docs/RAG_SECURITY.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/RAG_SECURITY.md), and [docs/RAG_EVALUATION.md](file:///Users/maheshs/Downloads/data-extractor-ai/docs/RAG_EVALUATION.md).

## Installing & Verifying Local Ollama Models (Manual Step — Not Run in Stage 1)

`ollama` is present at `/opt/homebrew/bin/ollama`. When ready for Stage 3, pull and verify models locally:

```bash
# Start Ollama bound to localhost only
OLLAMA_HOST=127.0.0.1:11434 ollama serve

# In another terminal, pull the approved local models
ollama pull bge-m3
ollama pull qwen3.5:4b
# Optional larger chat model after hardware suitability check:
# ollama pull qwen3.5:9b

# Verify installed models and localhost binding
ollama list
curl -s http://127.0.0.1:11434/api/tags
```
