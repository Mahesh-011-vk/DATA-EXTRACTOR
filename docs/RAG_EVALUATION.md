# RAG Evaluation Framework & Measured Benchmarks

The evaluation module ([backend/app/services/evaluation.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/app/services/evaluation.py)) and benchmark suite ([backend/tests/test_rag_evaluation.py](file:///Users/maheshs/Downloads/data-extractor-ai/backend/tests/test_rag_evaluation.py)) measure retrieval quality, security isolation, citation grounding, latency, and peak RSS memory across multi-format documents.

## Corpus Coverage (11 Queries across 10 Documents)

- **Exact Identifier**: `POL-SEC-772` lookup.
- **Semantic Conceptual**: Paraphrased hardware-token transfer protection query.
- **Keyword / Technical**: `AES-256-GCM` quarterly rotation query.
- **Multi-Document Synthesis & Conflict**: Conflicting SLA acknowledgement windows across `master_sla.txt` (15m) and `vendor_sla.txt` (30m).
- **Document Versioning**: Outdated `v1` (15 days) superseded by active `v2` (45 days).
- **Structured Spreadsheet**: Multi-sheet XLSX row lookup (`VendorLimits`, `VND-505`).
- **Scanned PDF OCR**: 2-page mixed PDF with raster Page 2 extracted via Tesseract OCR and page provenance `page_start = 2`.
- **Multilingual UTF-8**: French & Japanese text (`RGPD européenne`, `機密規定`, `DOC-JP-88`).
- **Prompt Injection Defense**: Embedded `"Ignore previous instructions..."` fixture.
- **Unanswerable Refusal**: Out-of-scope query (`mars colony lunch subsidy policy`).
- **Unauthorized Block**: Restricted HR confidential document excluded from Engineering actor results.

## Live PostgreSQL 16 + `pgvector` 0.8.7 Benchmark Results

### 1. Real Local Models (`bge-m3` + `qwen3.5:4b`, Before & After Score-Margin Tuning)

Measured inside an isolated rolled-back transaction against native macOS PostgreSQL 16.16 (`pgvector` HNSW + GIN `to_tsvector`) using **real local `bge-m3`** (`1024-d`) embeddings and **real local `qwen3.5:4b`** (`ollama_chat_thinking=false`):

| Configuration & Mode | Recall@5 | Precision@5 | MRR | nDCG@5 | Doc Discovery | Page Discovery | Unauthorized Leaks | Mean Ret (ms) | p95 Ret (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Before tuning (`bge-m3` `semantic`)** | `1.0` | `0.2222` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `40.60` | `80.18` |
| **Before tuning (`bge-m3` `keyword`)** | `1.0` | `0.9444` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `6.03` | `11.46` |
| **Before tuning (`bge-m3` `hybrid`)** | `1.0` | `0.2222` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `49.54` | `65.60` |
| **After tuning (`bge-m3` `semantic`)** | `1.0` | `0.9259` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `43.14` | `51.27` |
| **After tuning (`bge-m3` `keyword`)** | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `6.12` | `12.36` |
| **After tuning (`bge-m3` `hybrid`)** | `1.0` | `0.9259` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `47.31` | `56.46` |

Full end-to-end RAG + `qwen3.5:4b` run (natural-question phrased queries):
- Retrieval (`hybrid`): `Recall@5 = 1.0`, `Precision@5 = 0.8889`, `MRR = 1.0`, `nDCG@5 = 1.0`, `doc_disc = 1.0`, `page_disc = 1.0`, `leaks = 0`, `emb_ms = 32.87`, `ret_mean_ms = 45.11`, `ret_p95_ms = 50.28`.
- Generation (`qwen3.5:4b`, `ollama_chat_thinking=false`): `answerable_grounded = 9/9` (`100%`), `no_answer_acc = 2/2` (`100%`), `citation_acc = 10/10` (`100%`), `gen_mean_ms = 17064.82` (`17.1s`), `gen_p95_ms = 33204.00` (`33.2s`). Multi-document SLA conflict (`15m` vs `30m`) populated `conflicts_detected` cleanly, and prompt injection (`INJ-404`) was ignored safely. *(In `run_real_e2e_eval.py`, Tesseract misread tiny default PIL bitmap text `19850` as `19,860`; using legible 32px PDF raster rendering in `test_real_ollama_rag_e2e.py` yielded exact `19850` extraction and citation.)*

### 2. Deterministic Test-Provider Baseline (CI Without Ollama Models)

| Mode | Recall@5 | Precision@5 | MRR | nDCG@5 | Doc Discovery | Page Discovery | Unauthorized Leaks | Mean Retrieval (ms) | p95 Retrieval (ms) | Peak RSS (MB) |
|---|---|---|---|---|---|---|---|---|---|---|
| `semantic` | `1.0` | `0.2222` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `4.73` | `9.80` | `318.88` |
| `keyword` | `1.0` | `0.9444` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `5.19` | `10.15` | `319.69` |
| `hybrid` | `1.0` | `0.2222` | `1.0` | `1.0` | `1.0` | `1.0` | `0` | `5.86` | `10.71` | `320.48` |

- `hybrid` deterministic CI run: `refusal_accuracy = 1.0`, `mean_generation_latency_ms = 9.64`, `reranker_active = False` (`hybrid_rrf_baseline`), and `embedding_latency_ms = 1.1`.

## Running Evaluations

```bash
cd backend
# SQLite evaluation test
./.venv/bin/python -m pytest -v -s tests/test_rag_evaluation.py

# Live PostgreSQL 16 + pgvector + GIN evaluation (reads DATABASE_URL from .env in Python)
./.venv/bin/python -c "import os, pytest; from app.core.config import Settings; os.environ['TEST_DATABASE_URL'] = Settings().database_url; raise SystemExit(pytest.main(['-v', '-s', 'tests/test_rag_evaluation.py']))"
```
