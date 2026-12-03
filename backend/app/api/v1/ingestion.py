from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, get_db_session
from app.core.exceptions import AuthorizationDeniedError, ResourceNotFoundError
from app.models.document import DocumentVersion
from app.models.ingestion import IngestionJob
from app.repositories.document_repo import AuthContext
from app.schemas.rag import IngestionJobResponse
from app.services.document_service import get_authorized_document_or_403

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.get("/{job_id}", response_model=IngestionJobResponse)
def get_ingestion_job_status(
    job_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> IngestionJobResponse:
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise ResourceNotFoundError("Ingestion job not found.")
    if job.org_id != auth.org_id:
        raise AuthorizationDeniedError("You do not have permission to access this ingestion job.")

    ver = db.get(DocumentVersion, job.document_version_id)
    if ver is None:
        raise ResourceNotFoundError("Associated document version not found.")

    get_authorized_document_or_403(
        db,
        auth,
        ver.document_id,
        action="ingestion.read",
        ip_address=get_client_ip(request),
        allow_quarantined_for_admin=True,
    )
    return IngestionJobResponse(
        id=job.id,
        document_version_id=job.document_version_id,
        celery_task_id=job.celery_task_id,
        status=job.status,
        current_stage=job.current_stage,
        progress_pct=job.progress_pct,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        error_category=job.error_category,
        error_detail=job.error_detail,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
    )
