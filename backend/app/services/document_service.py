from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    AuthorizationDeniedError,
    QuarantinedFileError,
    ResourceNotFoundError,
    ValidationRejectedError,
)
from app.core.security import utc_now
from app.models.auth import RoleName
from app.models.conversation import Conversation
from app.models.document import (
    ClassificationLevel,
    Document,
    DocumentAccessPolicy,
    DocumentMetadata,
    DocumentVersion,
    DuplicateCandidate,
)
from app.models.ingestion import IngestionJob
from app.repositories.document_repo import AuthContext, DocumentRepository
from app.services.audit_service import record_audit_event
from app.services.extraction import extract_fields, extract_text_from_bytes
from app.services.indexing import create_or_get_ingestion_job
from app.services.malware import MalwareScanner, scan_uploaded_bytes
from app.services.storage import StorageBackend, build_storage_key
from app.services.upload_guard import ValidatedUpload


def _enforce_quotas(repo: DocumentRepository, actor: AuthContext, incoming_bytes: int, settings: Settings) -> None:
    org_used, user_used = repo.get_usage_bytes(actor.org_id, actor.user_id)
    if org_used + incoming_bytes > settings.default_org_quota_mb * 1024 * 1024:
        raise ValidationRejectedError("Organization storage quota exceeded.", code="org_quota_exceeded", status_code=413)
    if user_used + incoming_bytes > settings.default_user_quota_mb * 1024 * 1024:
        raise ValidationRejectedError("User storage quota exceeded.", code="user_quota_exceeded", status_code=413)


def ingest_uploaded_document(
    db: Session,
    settings: Settings,
    storage: StorageBackend,
    actor: AuthContext,
    validated: ValidatedUpload,
    *,
    classification_level: str = ClassificationLevel.DEPARTMENT.value,
    department_id: uuid.UUID | None = None,
    title: str | None = None,
    category: str | None = None,
    ip_address: str | None = None,
    scanner: MalwareScanner | None = None,
    existing_document: Document | None = None,
) -> tuple[Document, DocumentVersion, dict | None]:
    """
    Store uploaded file in private storage, scan for malware BEFORE extraction,
    and persist immutable DocumentVersion + extracted fields only when clean.
    """
    if actor.role_name == RoleName.READ_ONLY_AUDITOR.value:
        record_audit_event(
            db,
            event_type="document.upload.denied",
            resource_type="document",
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("Read-only auditors cannot upload or modify documents.")

    repo = DocumentRepository(db)
    if existing_document is not None:
        if not repo.has_permission(actor, existing_document, "write"):
            record_audit_event(
                db,
                event_type="document.version.denied",
                resource_type="document",
                resource_id=str(existing_document.id),
                org_id=actor.org_id,
                actor_user_id=actor.user_id,
                outcome="denied",
                ip_address=ip_address,
            )
            raise AuthorizationDeniedError("You do not have permission to upload a new version of this document.")
        if existing_document.legal_hold:
            raise ValidationRejectedError("Document is under legal hold.", code="legal_hold", status_code=423)

    _enforce_quotas(repo, actor, validated.size_bytes, settings)

    # Validate classification value
    try:
        ClassificationLevel(classification_level)
    except ValueError as exc:
        raise ValidationRejectedError("Invalid classification level.", code="invalid_classification", status_code=400) from exc

    doc_id = existing_document.id if existing_document is not None else uuid.uuid4()
    version_id = uuid.uuid4()
    storage_key = build_storage_key(actor.org_id, doc_id, version_id)

    # Decision 5: scan BEFORE extraction or RAG ingestion.
    scan = scan_uploaded_bytes(validated.raw_bytes, settings, scanner=scanner)

    if scan.status == "infected":
        record_audit_event(
            db,
            event_type="document.upload.infected_rejected",
            resource_type="document",
            resource_id=str(doc_id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="quarantined",
            ip_address=ip_address,
            details={"signature": scan.signature, "sha256": validated.sha256_hash},
        )
        raise QuarantinedFileError("Malware detected in uploaded file; processing blocked.")

    storage.put_bytes(storage_key, validated.raw_bytes)

    if existing_document is None:
        target_dept = department_id or actor.department_id
        clean_category = category.strip()[:120] if category and category.strip() else None
        doc = Document(
            id=doc_id,
            org_id=actor.org_id,
            department_id=target_dept,
            owner_id=actor.user_id,
            title=(title or validated.original_filename)[:500],
            original_filename=validated.original_filename,
            category=clean_category,
            classification_level=classification_level,
            status="quarantined" if scan.status == "quarantined" else "active",
        )
        db.add(doc)
        db.flush()
        next_version_num = 1
    else:
        doc = existing_document
        if category and category.strip():
            doc.category = category.strip()[:120]
        max_ver = db.scalar(
            select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
                DocumentVersion.document_id == doc.id
            )
        )
        next_version_num = int(max_ver or 0) + 1

    version = DocumentVersion(
        id=version_id,
        document_id=doc.id,
        org_id=actor.org_id,
        version_number=next_version_num,
        original_filename=validated.original_filename,
        declared_mime=validated.declared_mime,
        detected_mime=validated.detected_mime,
        file_ext=validated.ext,
        size_bytes=validated.size_bytes,
        sha256_hash=validated.sha256_hash,
        storage_key=storage_key,
        storage_backend=storage.backend_name,
        malware_scan_status=scan.status,
        malware_scan_detail=scan.detail,
        page_count=validated.page_count,
        processing_status="quarantined" if scan.status == "quarantined" else "extracting",
        created_by=actor.user_id,
    )
    db.add(version)
    db.flush()

    if scan.status != "clean":
        # Quarantined files stay safely stored without updating active pointer or extracting text.
        if existing_document is None:
            doc.current_version_id = version.id
            db.add(doc)
        record_audit_event(
            db,
            event_type="document.upload.quarantined",
            resource_type="document_version",
            resource_id=str(version.id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="quarantined",
            ip_address=ip_address,
            details={"detail": scan.detail, "sha256": validated.sha256_hash},
        )
        return doc, version, None

    # Exact duplicate detection scoped within organization
    existing_dup = db.scalars(
        select(DocumentVersion)
        .where(
            DocumentVersion.org_id == actor.org_id,
            DocumentVersion.sha256_hash == validated.sha256_hash,
            DocumentVersion.id != version.id,
        )
        .limit(1)
    ).first()
    if existing_dup is not None:
        db.add(
            DuplicateCandidate(
                org_id=actor.org_id,
                source_version_id=version.id,
                target_version_id=existing_dup.id,
                match_type="exact_sha256",
                similarity_score=1.0,
                review_status="pending",
            )
        )

    try:
        text, method, extracted_pages = extract_text_from_bytes(validated.raw_bytes, validated.ext, settings)
    except Exception as exc:
        version.processing_status = "failed"
        version.error_code = exc.__class__.__name__
        version.error_message = "Document text extraction failed."
        if existing_document is None:
            doc.current_version_id = version.id
        db.add(version)
        db.add(doc)
        record_audit_event(
            db,
            event_type="document.extraction.failed",
            resource_type="document_version",
            resource_id=str(version.id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="error",
            ip_address=ip_address,
            details={"error_code": exc.__class__.__name__},
        )
        raise ValidationRejectedError(
            f"Could not extract text from file ({exc.__class__.__name__}).",
            code="extraction_failed",
            status_code=422,
        ) from exc

    if not text.strip():
        version.processing_status = "failed"
        version.error_code = "empty_text"
        version.error_message = "No readable text found."
        if existing_document is None:
            doc.current_version_id = version.id
        db.add(version)
        db.add(doc)
        db.commit()
        raise ValidationRejectedError(
            "No text was found. The document may be blank or require OCR dependencies.",
            code="no_text_found",
            status_code=422,
        )

    fields = extract_fields(text, validated.original_filename)
    version.extracted_text = text
    version.text_char_count = len(text)
    version.extraction_method = method
    if extracted_pages is not None and version.page_count is None:
        version.page_count = extracted_pages
    version.processing_status = "extracted"
    doc.current_version_id = version.id
    doc.status = "active"
    doc.updated_at = utc_now()

    db.add(
        DocumentMetadata(
            document_version_id=version.id,
            org_id=actor.org_id,
            source="heuristic",
            key="extracted_fields",
            value_json=fields,
            verified=False,
        )
    )
    db.add(version)
    db.add(doc)

    queued_job: IngestionJob | None = None
    if settings.rag_enabled:
        queued_job = create_or_get_ingestion_job(db, doc=doc, version=version, settings=settings)

    record_audit_event(
        db,
        event_type="document.uploaded",
        resource_type="document",
        resource_id=str(doc.id),
        org_id=actor.org_id,
        actor_user_id=actor.user_id,
        outcome="success",
        ip_address=ip_address,
        details={"version": version.version_number, "sha256": validated.sha256_hash, "ext": validated.ext},
    )

    if queued_job is not None and settings.app_env != "test":
        enqueue_ingestion_job(db, queued_job, settings, storage=storage)

    return doc, version, fields


def enqueue_ingestion_job(
    db: Session,
    job: IngestionJob,
    settings: Settings,
    storage: StorageBackend | None = None,
) -> IngestionJob:
    """Dispatch committed IngestionJob to Celery, or execute inline when serverless sync mode is enabled."""
    if not settings.rag_enabled:
        return job
    if settings.serverless_sync_ingestion or settings.celery_task_always_eager:
        from app.services.indexing import run_ingestion_job
        from app.services.storage import get_storage_backend

        active_storage = storage or get_storage_backend(settings)
        try:
            return run_ingestion_job(db, job_id=job.id, settings=settings, storage=active_storage)
        except Exception as exc:
            refreshed = db.get(IngestionJob, job.id)
            if refreshed is not None:
                return refreshed
            job.error_category = exc.__class__.__name__
            job.error_detail = "Inline ingestion execution failed."
            return job
    try:
        from app.workers.ingestion_tasks import ingest_document_version_task

        async_result = ingest_document_version_task.delay(str(job.id))
        job.celery_task_id = str(async_result.id)
        db.add(job)
        db.commit()
    except Exception as exc:
        job.error_category = f"queue_dispatch_{exc.__class__.__name__}"
        job.error_detail = "Background worker dispatch pending."
        db.add(job)
        db.commit()
    return job


def get_authorized_document_or_403(
    db: Session,
    actor: AuthContext,
    doc_id: uuid.UUID,
    *,
    action: str,
    ip_address: str | None = None,
    allow_quarantined_for_admin: bool = False,
) -> Document:
    repo = DocumentRepository(db)
    raw_doc = repo.get_by_id_raw(doc_id)
    if raw_doc is None:
        raise ResourceNotFoundError("Document not found.")
    doc = repo.get_accessible(actor, doc_id, allow_quarantined_for_admin=allow_quarantined_for_admin)
    if doc is None:
        record_audit_event(
            db,
            event_type=f"document.{action}.denied",
            resource_type="document",
            resource_id=str(doc_id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("You do not have permission to access this document.")
    return doc


def delete_document_completely(
    db: Session,
    storage: StorageBackend,
    actor: AuthContext,
    doc_id: uuid.UUID,
    *,
    ip_address: str | None = None,
) -> None:
    repo = DocumentRepository(db)
    raw_doc = repo.get_by_id_raw(doc_id)
    if raw_doc is None:
        raise ResourceNotFoundError("Document not found.")
    if not repo.has_permission(actor, raw_doc, "delete"):
        record_audit_event(
            db,
            event_type="document.delete.denied",
            resource_type="document",
            resource_id=str(doc_id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("You do not have permission to delete this document.")
    if raw_doc.legal_hold:
        raise ValidationRejectedError("Document cannot be deleted while under legal hold.", code="legal_hold", status_code=423)

    versions = list(
        db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == raw_doc.id)).all()
    )
    version_ids = [ver.id for ver in versions]
    storage_keys = [ver.storage_key for ver in versions]
    if version_ids:
        dup_rows = list(
            db.scalars(
                select(DuplicateCandidate).where(
                    DuplicateCandidate.source_version_id.in_(version_ids)
                    | DuplicateCandidate.target_version_id.in_(version_ids)
                )
            ).all()
        )
        for dup in dup_rows:
            db.delete(dup)
    raw_doc.current_version_id = None
    db.flush()

    # Remove dangling document IDs from scoped conversations
    convos = list(db.scalars(select(Conversation).where(Conversation.org_id == raw_doc.org_id)).all())
    for conv in convos:
        if conv.scope_document_ids and raw_doc.id in conv.scope_document_ids:
            conv.scope_document_ids = [did for did in conv.scope_document_ids if did != raw_doc.id]
            db.add(conv)

    db.delete(raw_doc)
    db.flush()
    for key in storage_keys:
        storage.delete(key)

    record_audit_event(
        db,
        event_type="document.deleted",
        resource_type="document",
        resource_id=str(doc_id),
        org_id=actor.org_id,
        actor_user_id=actor.user_id,
        outcome="success",
        ip_address=ip_address,
        details={"versions_removed": len(storage_keys)},
    )


def grant_document_policy(
    db: Session,
    actor: AuthContext,
    doc_id: uuid.UUID,
    *,
    principal_type: str,
    principal_id: uuid.UUID,
    permission: str,
    ip_address: str | None = None,
) -> DocumentAccessPolicy:
    repo = DocumentRepository(db)
    doc = repo.get_by_id_raw(doc_id)
    if doc is None:
        raise ResourceNotFoundError("Document not found.")
    if not repo.has_permission(actor, doc, "manage"):
        record_audit_event(
            db,
            event_type="document.policy.denied",
            resource_type="document",
            resource_id=str(doc_id),
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("You do not have permission to manage policies for this document.")

    if principal_type not in {"user", "department", "group", "role", "org"}:
        raise ValidationRejectedError("Invalid principal type.", code="invalid_principal", status_code=400)
    if permission not in {"read", "write", "manage", "delete"}:
        raise ValidationRejectedError("Invalid permission.", code="invalid_permission", status_code=400)

    existing = db.scalars(
        select(DocumentAccessPolicy).where(
            DocumentAccessPolicy.document_id == doc.id,
            DocumentAccessPolicy.principal_type == principal_type,
            DocumentAccessPolicy.principal_id == principal_id,
            DocumentAccessPolicy.permission == permission,
        )
    ).first()
    if existing is not None:
        return existing

    policy = DocumentAccessPolicy(
        document_id=doc.id,
        principal_type=principal_type,
        principal_id=principal_id,
        permission=permission,
        granted_by=actor.user_id,
    )
    db.add(policy)
    record_audit_event(
        db,
        event_type="document.policy.granted",
        resource_type="document_access_policy",
        resource_id=str(doc.id),
        org_id=actor.org_id,
        actor_user_id=actor.user_id,
        outcome="success",
        ip_address=ip_address,
        details={"principal_type": principal_type, "principal_id": str(principal_id), "permission": permission},
    )
    return policy
