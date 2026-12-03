# Local AI Inference & Native macOS Runbook (Apple Silicon M3)

All AI inference defaults to local Ollama (`ALLOW_EXTERNAL_AI=false`) on `http://127.0.0.1:11434`. Never enable external AI endpoints unless explicitly required by enterprise policy.

## Configured Model Targets

- **Embeddings**: `OLLAMA_EMBEDDING_MODEL=bge-m3` (`EMBEDDING_DIMENSIONS=1024`, stored in `embedding_records.embedding VECTOR(1024)`).
- **Grounded Chat**: `OLLAMA_CHAT_MODEL=qwen3.5:4b` (JSON structured citation mode).
- **Optional Reranker**: Disabled by default (`RAG_RERANKER_ENABLED=false`); setting `true` uses `RAG_RERANKER_MODEL=BAAI/bge-reranker-v2-m3` when local weights exist and cleanly falls back to RRF baseline otherwise.

## Current Machine Ollama Status

Verified on this MacBook Air M3 (16 GiB Unified Memory, `ollama 0.34.2` running on `127.0.0.1:11434`):

- **`bge-m3:latest`** (`1.2 GB` on disk, F16 BERT `566.7M`, `1024` dims, `673 MB` active Metal VRAM): Installed, SHA-256 verified, and tested via `/api/embed` (`2713.98 ms` cold / `33.77 ms` warm).
- **`qwen3.5:4b`** (`3.3 GB` on disk, Q4_K_M `4.2B`, `3146 MB` active Metal VRAM): Installed, SHA-256 verified, and tested via `/api/chat` (`1.20 s` structured JSON with `OLLAMA_CHAT_THINKING=false`, vs `92.85 s` when default thinking trace runs during cold load).
- **`llama3.2:3b`** (`2.0 GB`): Preserved untouched.
- `/api/v1/health/ready` reports `ai_provider.runtime.status = "ok"` with `ALLOW_EXTERNAL_AI=false`.

> **macOS Proxy TLS Note:** Behind a session HTTPS proxy (`HTTPS_PROXY` + `SSL_CERT_FILE`), Go binaries on macOS validate against Apple `Security.framework` rather than `SSL_CERT_FILE`. Verified model downloads can stream through `HTTPS_PROXY` + `SSL_CERT_FILE` into `/Users/maheshs/.ollama/models/` while enforcing strict TLS and SHA-256 digest checks.

## Installing / Re-verifying Local RAG Models

```bash
# 1. Start local Ollama bound strictly to loopback
OLLAMA_HOST=127.0.0.1:11434 ollama serve

# 2. Pull the required embedding & chat models
ollama pull bge-m3
ollama pull qwen3.5:4b

# 3. Verify loopback health & model list (bypass HTTP_PROXY if set)
curl --noproxy 127.0.0.1 -s http://127.0.0.1:11434/api/tags
```

## Full Native Startup Sequence

1. **PostgreSQL 16 + Redis**: Ensure Homebrew services are running (`brew services list`), and run `cd backend && ./.venv/bin/python -m alembic upgrade head`.
2. **ClamAV Daemon**: `/opt/homebrew/opt/clamav/sbin/clamd --config-file=/opt/homebrew/etc/clamav/clamd.conf`
3. **Ollama Server**: `OLLAMA_HOST=127.0.0.1:11434 ollama serve`
4. **Celery Ingestion Worker**: `cd backend && ./.venv/bin/celery -A app.workers.celery_app worker --loglevel=info --concurrency=2`
5. **FastAPI Backend**: `cd backend && ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000`
6. **React Frontend**: `cd frontend && ./node_modules/.bin/vite --host 127.0.0.1 --port 5173`
7. Verify readiness via `curl --noproxy 127.0.0.1 -s http://127.0.0.1:8000/api/v1/health/ready`.
