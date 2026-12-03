# Hybrid Retrieval & Ranking Specification

## Retrieval Modes

`POST /api/v1/search` and `POST /api/v1/chat` support three explicit retrieval modes in [backend/app/services/retrieval.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/retrieval.py):

1. **`semantic`**: Dense vector similarity over 1024-dimensional embeddings (`OllamaEmbeddingProvider`, `bge-m3`) using PostgreSQL `pgvector` HNSW cosine distance (`embedding_records.embedding <=> query_embedding`). Similarity score reported as `1.0 - cosine_distance`.
2. **`keyword`**: PostgreSQL Full-Text Search over `document_chunks.content_tsv` (`GIN` index) with `websearch_to_tsquery('english', query)` and `ts_rank_cd`, augmented with parameterized case-insensitive matching (`ILIKE`) and score boosting (`+0.25` per matched code) for exact identifiers such as `INV-2026-4091`, `POL-SEC-772`, or `CONTROL-904`, plus multi-term OR fallback when strict conjunctive FTS returns zero rows.
3. **`hybrid` (Default)**: Combines dense semantic candidates and lexical keyword candidates via Reciprocal Rank Fusion (`reciprocal_rank_fusion`, smoothing constant `k = 60`):

$$\text{RRF}(d) = \frac{1.0}{60 + \text{rank}_{\text{semantic}}(d)} + \frac{1.0}{60 + \text{rank}_{\text{keyword}}(d)}$$

## Mandatory SQL Filtering Before Scoring

Every retrieval query applies `_build_authorized_chunk_predicates(actor, filters)` **inside SQL before candidate selection or HNSW/GIN sorting**:

- `DocumentRepository.build_read_acl_clause(actor)` (organization tenant boundary, department match, confidential/restricted owner or `document_access_policies` user/group grant)
- `Document.status == "active"` and `Document.deleted_at.is_(None)`
- `DocumentVersion.id == Document.current_version_id` (supersedes outdated versions automatically)
- `DocumentVersion.malware_scan_status == "clean"`
- `DocumentVersion.processing_status == "indexed"`
- Optional metadata scopes: `document_ids`, `department_id`, `category`, `classification_level`, `element_type`

## Relevance Thresholding & Margin Pruning

Unreranked dense vector queries can otherwise pad `top_k` with low-similarity corpus chunks (measured `Precision@5 = 0.2222` on real `bge-m3` before gating). To keep retrieval context focused without suppressing keyword matches:

- `RAG_MIN_SEMANTIC_SIMILARITY` (default `0.42`): Drops pure dense-vector tail hits below cosine similarity `0.42`.
- `RAG_SCORE_MARGIN_DROP` (default `0.14`): When `keyword_score` is absent and reranking is inactive, retains chunks within `max(0.42, best_vector_score - 0.14)` while **always** retaining keyword/identifier hits (`keyword_score > 0`).
- Multi-term GIN FTS fallback requires at least `2` matching query terms whenever the query contains `>= 3` content words (avoiding single common-word collisions like `"policy"` on unrelated out-of-scope questions).

## Reranking Configuration & Transparent Status

- Configured via `RAG_RERANKER_ENABLED` (default `false`), `RAG_RERANKER_MODEL` (`BAAI/bge-reranker-v2-m3`), `RAG_RERANK_CANDIDATE_K` (`20`), and `RAG_RERANK_TIMEOUT_SECONDS` (`10.0`).
- When disabled or local cross-encoder weights are absent, `get_reranker_provider()` fails open to `NoOpRerankerProvider` (`hybrid_rrf_baseline`) and reports `reranker_active: false`, `reranker_provider`, and `reranker_reason` in both `/api/v1/search` responses and `ChatMessage.retrieval_metadata_json`.
