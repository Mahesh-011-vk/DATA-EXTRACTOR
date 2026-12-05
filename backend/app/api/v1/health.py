from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

try:
    import redis
except ImportError:  # pragma: no cover - optional in serverless deployments without Redis
    redis = None  # type: ignore[assignment]

from app.api.deps import get_db_session, get_malware_scanner, get_settings_from_request, get_storage
from app.db.session import check_database_health
from app.models.ingestion import DocumentChunk, EmbeddingRecord
from app.services.ai_providers import check_ai_health, get_reranker_provider
from app.services.malware import MalwareScanner
from app.services.storage import StorageBackend

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def liveness(request: Request) -> dict[str, object]:
    settings = get_settings_from_request(request)
    return {
        "status": "ok",
        "service": settings.app_name,
        "instant_workspace_enabled": settings.allow_instant_workspace,
    }


@router.get("")
@router.get("/ready")
def readiness(
    request: Request,
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> dict[str, object]:
    settings = get_settings_from_request(request)

    db_status: dict[str, object]
    try:
        db_status = check_database_health(db)
    except Exception as exc:
        db_status = {"status": "error", "detail": exc.__class__.__name__}

    storage_status = storage.health_check()

    redis_status: dict[str, object]
    if settings.app_env == "test":
        redis_status = {"status": "skipped_in_test"}
    elif settings.serverless_sync_ingestion:
        redis_status = {"status": "inline_serverless", "mode": "serverless_inline"}
    elif redis is None:
        redis_status = {"status": "unavailable", "detail": "redis_package_not_installed"}
    else:
        try:
            client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1.0, socket_timeout=1.0)
            redis_status = {"status": "ok" if client.ping() else "error"}
        except Exception as exc:
            redis_status = {"status": "unavailable", "detail": exc.__class__.__name__}

    if settings.app_env == "test":
        worker_status: dict[str, object] = {"status": "skipped_in_test", "active_workers": 0}
    elif settings.serverless_sync_ingestion:
        worker_status = {"status": "inline_serverless", "active_workers": 1, "mode": "serverless_inline"}
    else:
        try:
            from app.workers.celery_app import celery_app

            replies = celery_app.control.ping(timeout=0.6)
            worker_status = {
                "status": "ok" if replies else "unavailable",
                "active_workers": len(replies) if replies else 0,
            }
        except Exception as exc:
            worker_status = {"status": "unavailable", "active_workers": 0, "detail": exc.__class__.__name__}

    if settings.malware_scan_policy in {"dev_skip", "upload_guard_only"}:
        malware_status: dict[str, object] = {
            "status": settings.malware_scan_policy,
            "policy": settings.malware_scan_policy,
        }
    else:
        malware_status = {**scanner.ping(), "policy": settings.malware_scan_policy}

    if settings.app_env == "test":
        ai_runtime: dict[str, object] = {"status": "skipped_in_test"}
    else:
        ai_runtime = check_ai_health(settings)

    reranker_status = get_reranker_provider(settings).status()

    try:
        chunk_count = int(db.scalar(select(func.count(DocumentChunk.id))) or 0)
        vector_count = int(db.scalar(select(func.count(EmbeddingRecord.id))) or 0)
        pgvector_ok = db_status.get("pgvector") is True or db_status.get("dialect") != "postgresql"
        search_index_status: dict[str, object] = {
            "status": "ok" if (db_status.get("status") == "ok" and pgvector_ok and settings.rag_enabled) else "degraded",
            "rag_enabled": settings.rag_enabled,
            "indexed_chunks": chunk_count,
            "indexed_vectors": vector_count,
            "vector_index": "pgvector_hnsw" if db_status.get("dialect") == "postgresql" else "sqlite_fallback",
            "fts_index": "gin_english" if db_status.get("dialect") == "postgresql" else "token_fallback",
        }
    except Exception as exc:
        search_index_status = {"status": "unavailable", "detail": exc.__class__.__name__}

    overall_ok = db_status.get("status") == "ok" and storage_status.get("status") == "ok"
    return {
        "status": "ok" if overall_ok else "degraded",
        "environment": settings.app_env,
        "components": {
            "database": db_status,
            "storage": storage_status,
            "redis": redis_status,
            "workers": worker_status,
            "malware_scanner": malware_status,
            "search_index": search_index_status,
            "ai_provider": {
                "provider": settings.ai_provider,
                "embedding_model": (
                    settings.external_embedding_model
                    if settings.embedding_provider == "external_openai"
                    else settings.ollama_embedding_model
                ),
                "embedding_dimensions": settings.embedding_dimensions,
                "chat_model": (
                    settings.external_chat_model
                    if settings.ai_provider == "external_openai"
                    else settings.ollama_chat_model
                ),
                "external_ai_enabled": settings.allow_external_ai,
                "rag_enabled": settings.rag_enabled,
                "runtime": ai_runtime,
                "reranker": reranker_status,
            },
        },
    }
