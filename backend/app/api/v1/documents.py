from __future__ import annotations

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_current_user,
    get_current_user_with_csrf,
    get_db_session,
    get_malware_scanner,
    get_settings_from_request,
    get_storage,
)
from app.core.exceptions import (
    AuthorizationDeniedError,
    ProviderNotConfiguredError,
    QuarantinedFileError,
    ResourceNotFoundError,
)
from app.models.auth import Department, Group, User
from app.models.document import Document, DocumentAccessPolicy, DocumentMetadata, DocumentVersion
from app.models.ingestion import IngestionJob
from app.repositories.document_repo import AuthContext, DocumentRepository
from app.schemas.auth import MessageResponse
from app.schemas.documents import (
    DocumentDetailResponse,
    DocumentListItem,
    DocumentListResponse,
    DocumentPolicyCreateRequest,
    DocumentPolicyResponse,
    DocumentStatsResponse,
    DocumentVersionSummary,
    IngestionJobSummary,
    ShareDepartmentSummary,
    ShareGroupSummary,
    SharePrincipalsResponse,
    ShareUserSummary,
)
from app.schemas.rag import IngestionJobResponse
from app.services.audit_service import record_audit_event
from app.services.document_service import (
    delete_document_completely,
    enqueue_ingestion_job,
    get_authorized_document_or_403,
    grant_document_policy,
    ingest_uploaded_document,
)
from app.services.indexing import create_or_get_ingestion_job
from app.services.malware import MalwareScanner
from app.services.storage import StorageBackend
from app.services.upload_guard import validate_upload_file

router = APIRouter(prefix="/documents", tags=["documents"])


def _to_version_summary(ver: DocumentVersion | None) -> DocumentVersionSummary | None:
    if ver is None:
        return None
    return DocumentVersionSummary(
        id=ver.id,
        version_number=ver.version_number,
        original_filename=ver.original_filename,
        detected_mime=ver.detected_mime,
        file_ext=ver.file_ext,
        size_bytes=ver.size_bytes,
        sha256_hash=ver.sha256_hash,
        malware_scan_status=ver.malware_scan_status,
        processing_status=ver.processing_status,
        extraction_method=ver.extraction_method,
        page_count=ver.page_count,
        text_char_count=ver.text_char_count,
        created_at=ver.created_at,
    )


def _to_job_summary(job: IngestionJob | None) -> IngestionJobSummary | None:
    if job is None:
        return None
    return IngestionJobSummary(
        id=job.id,
        status=job.status,
        current_stage=job.current_stage,
        progress_pct=job.progress_pct,
        error_category=job.error_category,
        error_detail=job.error_detail,
        updated_at=job.finished_at or job.started_at or job.created_at,
    )


def _get_latest_jobs_for_versions(
    db: Session, version_ids: list[uuid.UUID]
) -> dict[uuid.UUID, IngestionJob]:
    if not version_ids:
        return {}
    rows = list(
        db.scalars(
            select(IngestionJob)
            .where(IngestionJob.document_version_id.in_(version_ids))
            .order_by(IngestionJob.created_at.desc())
        ).all()
    )
    latest: dict[uuid.UUID, IngestionJob] = {}
    for row in rows:
        if row.document_version_id not in latest:
            latest[row.document_version_id] = row
    return latest


def _load_org_display_maps(
    db: Session, docs: list[Document]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, tuple[str, str]]]:
    owner_ids = {d.owner_id for d in docs}
    dept_ids = {d.department_id for d in docs if d.department_id is not None}
    owners: dict[uuid.UUID, str] = {}
    if owner_ids:
        for uid, fname in db.execute(select(User.id, User.full_name).where(User.id.in_(owner_ids))).all():
            owners[uid] = fname
    depts: dict[uuid.UUID, tuple[str, str]] = {}
    if dept_ids:
        for did, dname, dcode in db.execute(
            select(Department.id, Department.name, Department.code).where(Department.id.in_(dept_ids))
        ).all():
            depts[did] = (dname, dcode)
    return owners, depts


def _to_list_item(
    doc: Document,
    job: IngestionJob | None = None,
    owners: dict[uuid.UUID, str] | None = None,
    depts: dict[uuid.UUID, tuple[str, str]] | None = None,
) -> DocumentListItem:
    dept_info = depts.get(doc.department_id) if (depts and doc.department_id) else None
    return DocumentListItem(
        id=doc.id,
        org_id=doc.org_id,
        department_id=doc.department_id,
        owner_id=doc.owner_id,
        title=doc.title,
        original_filename=doc.original_filename,
        category=doc.category,
        owner_name=owners.get(doc.owner_id) if owners else None,
        department_name=dept_info[0] if dept_info else None,
        department_code=dept_info[1] if dept_info else None,
        classification_level=doc.classification_level,
        status=doc.status,
        legal_hold=doc.legal_hold,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        current_version=_to_version_summary(doc.current_version),
        latest_ingestion_job=_to_job_summary(job),
    )


@router.post("", response_model=DocumentDetailResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    classification_level: str = Form(default="department"),
    title: str | None = Form(default=None),
    category: str | None = Form(default=None),
    department_id: uuid.UUID | None = Form(default=None),
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> DocumentDetailResponse:
    settings = get_settings_from_request(request)
    validated = await validate_upload_file(file, settings)
    doc, version, fields = ingest_uploaded_document(
        db,
        settings,
        storage,
        auth,
        validated,
        classification_level=classification_level,
        department_id=department_id,
        title=title,
        category=category,
        ip_address=get_client_ip(request),
        scanner=scanner,
    )
    if version.malware_scan_status != "clean":
        response.status_code = status.HTTP_202_ACCEPTED
    latest_job = _get_latest_jobs_for_versions(db, [version.id]).get(version.id)
    owners, depts = _load_org_display_maps(db, [doc])
    dept_info = depts.get(doc.department_id) if doc.department_id else None
    return DocumentDetailResponse(
        id=doc.id,
        org_id=doc.org_id,
        department_id=doc.department_id,
        owner_id=doc.owner_id,
        title=doc.title,
        original_filename=doc.original_filename,
        category=doc.category,
        owner_name=owners.get(doc.owner_id),
        department_name=dept_info[0] if dept_info else None,
        department_code=dept_info[1] if dept_info else None,
        classification_level=doc.classification_level,
        status=doc.status,
        legal_hold=doc.legal_hold,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        current_version=_to_version_summary(version),
        latest_ingestion_job=_to_job_summary(latest_job),
        text=(version.extracted_text[:200_000] if version.extracted_text else None),
        truncated=bool(version.extracted_text and len(version.extracted_text) > 200_000),
        fields=fields,
    )


@router.get("/stats", response_model=DocumentStatsResponse)
def get_document_stats(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> DocumentStatsResponse:
    stats = DocumentRepository(db).get_accessible_stats(auth)
    return DocumentStatsResponse(**stats)


@router.get("/principals", response_model=SharePrincipalsResponse)
def list_share_principals(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> SharePrincipalsResponse:
    users = list(
        db.scalars(
            select(User)
            .where(User.org_id == auth.org_id, User.is_active.is_(True))
            .order_by(User.full_name.asc())
            .limit(200)
        ).all()
    )
    depts = list(
        db.scalars(
            select(Department).where(Department.org_id == auth.org_id).order_by(Department.name.asc())
        ).all()
    )
    groups = list(
        db.scalars(
            select(Group).where(Group.org_id == auth.org_id).order_by(Group.name.asc())
        ).all()
    )
    return SharePrincipalsResponse(
        users=[
            ShareUserSummary(id=u.id, full_name=u.full_name, email=u.email, department_id=u.department_id)
            for u in users
        ],
        departments=[ShareDepartmentSummary(id=d.id, name=d.name, code=d.code) for d in depts],
        groups=[ShareGroupSummary(id=g.id, name=g.name, department_id=g.department_id) for g in groups],
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=200),
    status_filter: str | None = Query(default=None),
    department_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None, max_length=120),
    classification_level: str | None = Query(default=None, max_length=32),
    file_ext: str | None = Query(default=None, max_length=16),
    processing_status: str | None = Query(default=None, max_length=32),
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    sort_by: Literal["updated_at", "created_at", "original_filename", "classification_level"] = Query(default="updated_at"),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> DocumentListResponse:
    repo = DocumentRepository(db)
    docs, total = repo.list_accessible(
        auth,
        limit=limit,
        offset=offset,
        search=search,
        status_filter=status_filter,
        department_id=department_id,
        category=category,
        classification_level=classification_level,
        file_ext=file_ext,
        processing_status=processing_status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    version_ids = [doc.current_version_id for doc in docs if doc.current_version_id is not None]
    jobs_by_ver = _get_latest_jobs_for_versions(db, version_ids)
    owners, depts = _load_org_display_maps(db, docs)
    return DocumentListResponse(
        items=[
            _to_list_item(
                doc,
                jobs_by_ver.get(doc.current_version_id) if doc.current_version_id else None,
                owners=owners,
                depts=depts,
            )
            for doc in docs
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{doc_id}", response_model=DocumentDetailResponse)
def get_document(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> DocumentDetailResponse:
    doc = get_authorized_document_or_403(
        db,
        auth,
        doc_id,
        action="read",
        ip_address=get_client_ip(request),
        allow_quarantined_for_admin=True,
    )
    ver = doc.current_version
    fields = None
    text = None
    if ver is not None and ver.malware_scan_status == "clean":
        text = ver.extracted_text
        meta = db.scalars(
            select(DocumentMetadata).where(
                DocumentMetadata.document_version_id == ver.id,
                DocumentMetadata.key == "extracted_fields",
            )
        ).first()
        if meta is not None and isinstance(meta.value_json, dict):
            fields = meta.value_json

    latest_job = _get_latest_jobs_for_versions(db, [ver.id]).get(ver.id) if ver is not None else None
    owners, depts = _load_org_display_maps(db, [doc])
    dept_info = depts.get(doc.department_id) if doc.department_id else None
    return DocumentDetailResponse(
        id=doc.id,
        org_id=doc.org_id,
        department_id=doc.department_id,
        owner_id=doc.owner_id,
        title=doc.title,
        original_filename=doc.original_filename,
        category=doc.category,
        owner_name=owners.get(doc.owner_id),
        department_name=dept_info[0] if dept_info else None,
        department_code=dept_info[1] if dept_info else None,
        classification_level=doc.classification_level,
        status=doc.status,
        legal_hold=doc.legal_hold,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        current_version=_to_version_summary(ver),
        latest_ingestion_job=_to_job_summary(latest_job),
        text=(text[:200_000] if text else None),
        truncated=bool(text and len(text) > 200_000),
        fields=fields,
    )


@router.get("/{doc_id}/versions", response_model=list[DocumentVersionSummary])
def list_document_versions(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[DocumentVersionSummary]:
    doc = get_authorized_document_or_403(db, auth, doc_id, action="versions.read", ip_address=get_client_ip(request))
    versions = list(
        db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_number.desc())
        ).all()
    )
    return [_to_version_summary(v) for v in versions if v is not None]


@router.post("/{doc_id}/versions", response_model=DocumentDetailResponse, status_code=status.HTTP_201_CREATED)
async def upload_new_version(
    doc_id: uuid.UUID,
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> DocumentDetailResponse:
    settings = get_settings_from_request(request)
    existing_doc = DocumentRepository(db).get_by_id_raw(doc_id)
    if existing_doc is None:
        raise ResourceNotFoundError("Document not found.")
    validated = await validate_upload_file(file, settings)
    doc, version, fields = ingest_uploaded_document(
        db,
        settings,
        storage,
        auth,
        validated,
        classification_level=existing_doc.classification_level,
        ip_address=get_client_ip(request),
        scanner=scanner,
        existing_document=existing_doc,
    )
    if version.malware_scan_status != "clean":
        response.status_code = status.HTTP_202_ACCEPTED
    latest_job = _get_latest_jobs_for_versions(db, [version.id]).get(version.id)
    return DocumentDetailResponse(
        id=doc.id,
        org_id=doc.org_id,
        department_id=doc.department_id,
        owner_id=doc.owner_id,
        title=doc.title,
        original_filename=doc.original_filename,
        classification_level=doc.classification_level,
        status=doc.status,
        legal_hold=doc.legal_hold,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        current_version=_to_version_summary(version),
        latest_ingestion_job=_to_job_summary(latest_job),
        text=(version.extracted_text[:200_000] if version.extracted_text else None),
        truncated=bool(version.extracted_text and len(version.extracted_text) > 200_000),
        fields=fields,
    )


@router.get("/{doc_id}/download")
def download_document(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
) -> Response:
    doc = get_authorized_document_or_403(db, auth, doc_id, action="download", ip_address=get_client_ip(request))
    ver = doc.current_version
    if ver is None or ver.malware_scan_status != "clean":
        raise QuarantinedFileError("Document file is quarantined and cannot be downloaded.")

    raw = storage.get_bytes(ver.storage_key)
    record_audit_event(
        db,
        event_type="document.downloaded",
        resource_type="document",
        resource_id=str(doc.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"version": ver.version_number},
    )
    safe_filename = re.sub(r'["\\\r\n;]', "_", ver.original_filename)
    return Response(
        content=raw,
        media_type=ver.detected_mime,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{doc_id}/policies", response_model=list[DocumentPolicyResponse])
def list_document_policies(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[DocumentPolicyResponse]:
    doc = get_authorized_document_or_403(db, auth, doc_id, action="policy.read", ip_address=get_client_ip(request))
    policies = list(
        db.scalars(select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == doc.id)).all()
    )
    return [
        DocumentPolicyResponse(
            id=p.id,
            document_id=p.document_id,
            principal_type=p.principal_type,
            principal_id=p.principal_id,
            permission=p.permission,
            granted_by=p.granted_by,
            created_at=p.created_at,
        )
        for p in policies
    ]


@router.post("/{doc_id}/policies", response_model=DocumentPolicyResponse, status_code=status.HTTP_201_CREATED)
def add_document_policy(
    doc_id: uuid.UUID,
    payload: DocumentPolicyCreateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> DocumentPolicyResponse:
    policy = grant_document_policy(
        db,
        auth,
        doc_id,
        principal_type=payload.principal_type,
        principal_id=payload.principal_id,
        permission=payload.permission,
        ip_address=get_client_ip(request),
    )
    return DocumentPolicyResponse(
        id=policy.id,
        document_id=policy.document_id,
        principal_type=policy.principal_type,
        principal_id=policy.principal_id,
        permission=policy.permission,
        granted_by=policy.granted_by,
        created_at=policy.created_at,
    )


@router.delete("/{doc_id}/policies/{policy_id}", response_model=MessageResponse)
def remove_document_policy(
    doc_id: uuid.UUID,
    policy_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> MessageResponse:
    repo = DocumentRepository(db)
    doc = repo.get_by_id_raw(doc_id)
    if doc is None:
        raise ResourceNotFoundError("Document not found.")
    if not repo.has_permission(auth, doc, "manage"):
        raise AuthorizationDeniedError("You do not have permission to manage policies for this document.")
    policy = db.scalars(
        select(DocumentAccessPolicy).where(
            DocumentAccessPolicy.id == policy_id,
            DocumentAccessPolicy.document_id == doc.id,
        )
    ).first()
    if policy is None:
        raise ResourceNotFoundError("Policy not found.")
    db.delete(policy)
    record_audit_event(
        db,
        event_type="document.policy.revoked",
        resource_type="document_access_policy",
        resource_id=str(doc.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Access policy removed.")


@router.post("/{doc_id}/reindex", response_model=IngestionJobResponse, status_code=status.HTTP_202_ACCEPTED)
def reindex_document(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> IngestionJobResponse:
    settings = get_settings_from_request(request)
    if not settings.rag_enabled:
        raise ProviderNotConfiguredError("RAG indexing is disabled in configuration.")
    repo = DocumentRepository(db)
    doc = repo.get_by_id_raw(doc_id)
    if doc is None:
        raise ResourceNotFoundError("Document not found.")
    if not repo.has_permission(auth, doc, "write"):
        record_audit_event(
            db,
            event_type="document.reindex.denied",
            resource_type="document",
            resource_id=str(doc_id),
            org_id=auth.org_id,
            actor_user_id=auth.user_id,
            outcome="denied",
            ip_address=get_client_ip(request),
        )
        raise AuthorizationDeniedError("You do not have permission to reindex this document.")

    ver = doc.current_version
    if ver is None or doc.status == "quarantined" or ver.malware_scan_status != "clean":
        raise QuarantinedFileError("Quarantined or unverified documents cannot be indexed.")

    job = create_or_get_ingestion_job(db, doc=doc, version=ver, settings=settings, force_reindex=True)
    record_audit_event(
        db,
        event_type="document.reindex.queued",
        resource_type="ingestion_job",
        resource_id=str(job.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"document_id": str(doc.id), "version": ver.version_number},
    )
    if settings.app_env != "test":
        job = enqueue_ingestion_job(db, job, settings)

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


@router.delete("/{doc_id}", response_model=MessageResponse)
def delete_document(
    doc_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
) -> MessageResponse:
    delete_document_completely(db, storage, auth, doc_id, ip_address=get_client_ip(request))
    return MessageResponse(message="Document and all stored versions deleted.")
