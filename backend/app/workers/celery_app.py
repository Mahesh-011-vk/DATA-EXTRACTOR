from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "data_extractor",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.ingestion_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    task_always_eager=settings.celery_task_always_eager,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    enable_utc=True,
)


@celery_app.task(name="app.workers.health_ping")
def health_ping() -> str:
    return "pong"


@celery_app.task(name="app.workers.db_health_ping")
def db_health_ping() -> dict[str, object]:
    """Read-only database connectivity and pgvector verification for Celery workers."""
    from app.db.session import check_database_health, get_session_factory

    session_factory = get_session_factory()
    with session_factory() as db:
        return check_database_health(db)
