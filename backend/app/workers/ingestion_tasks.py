from __future__ import annotations

import uuid

from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.models.ingestion import IngestionJob
from app.services.indexing import run_ingestion_job
from app.services.storage import get_storage_backend
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(
    bind=True,
    name="app.workers.ingest_document_version",
    max_retries=2,
    default_retry_delay=5,
)
def ingest_document_version_task(self, job_id: str) -> dict[str, object]:
    """Asynchronously chunk, embed, and index a malware-clean document version."""
    settings = get_settings()
    if not settings.rag_enabled:
        return {"job_id": job_id, "status": "skipped_rag_disabled"}

    session_factory = get_session_factory(settings)
    storage = get_storage_backend(settings)
    parsed_job_id = uuid.UUID(job_id)

    try:
        with session_factory() as db:
            job = db.get(IngestionJob, parsed_job_id)
            if job is not None and getattr(self.request, "id", None):
                job.celery_task_id = str(self.request.id)
                db.commit()
            result_job = run_ingestion_job(db, job_id=parsed_job_id, settings=settings, storage=storage)
            return {
                "job_id": str(result_job.id),
                "status": result_job.status,
                "stage": result_job.current_stage,
                "progress_pct": result_job.progress_pct,
                "error_category": result_job.error_category,
            }
    except OperationalError as exc:
        logger.warning("worker_transient_db_retry", job_id=job_id, exc_type=exc.__class__.__name__)
        raise self.retry(exc=exc, countdown=3)
