from __future__ import annotations

import io
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_db_session,
    get_legacy_actor,
    get_malware_scanner,
    get_settings_from_request,
    get_storage,
)
from app.core.exceptions import AuthorizationDeniedError, QuarantinedFileError, ValidationRejectedError
from app.core.security import utc_now
from app.models.auth import RoleName
from app.repositories.document_repo import AuthContext
from app.services.analytics import analyze_tabular_bytes
from app.services.audit_service import record_audit_event
from app.services.document_service import ingest_uploaded_document
from app.services.extraction import export_fields_to_csv_bytes, extract_fields, extract_text_from_bytes
from app.services.malware import MalwareScanner, scan_uploaded_bytes
from app.services.storage import StorageBackend
from app.services.upload_guard import validate_upload_file

legacy_router = APIRouter(prefix="/api", tags=["legacy"])


@legacy_router.get("/health")
def legacy_health(request: Request) -> dict[str, object]:
    settings = get_settings_from_request(request)
    return {
        "status": "ok",
        "name": settings.app_name,
        "max_file_mb": settings.max_file_mb,
        "time": utc_now().isoformat(),
    }


@legacy_router.post("/extract")
async def legacy_extract(
    request: Request,
    file: UploadFile = File(...),
    actor: AuthContext = Depends(get_legacy_actor),
    db: Session = Depends(get_db_session),
    storage: StorageBackend = Depends(get_storage),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> dict[str, Any]:
    if actor.role_name == RoleName.READ_ONLY_AUDITOR.value:
        raise AuthorizationDeniedError("Read-only auditors cannot upload documents for extraction.")
    settings = get_settings_from_request(request)
    validated = await validate_upload_file(file, settings)

    if not actor.is_anonymous_legacy:
        doc, version, fields = ingest_uploaded_document(
            db,
            settings,
            storage,
            actor,
            validated,
            ip_address=get_client_ip(request),
            scanner=scanner,
        )
        if version.malware_scan_status != "clean":
            raise QuarantinedFileError("Uploaded file was quarantined because malware scanning could not confirm it is clean.")
        text = version.extracted_text or ""
        return {
            "id": str(doc.id),
            "document_id": str(doc.id),
            "version_id": str(version.id),
            "filename": validated.original_filename,
            "file_type": validated.ext.lstrip(".").upper(),
            "size_bytes": validated.size_bytes,
            "extraction_method": version.extraction_method,
            "extracted_at": version.created_at.isoformat(),
            "text": text[:200_000],
            "truncated": len(text) > 200_000,
            "fields": fields,
        }

    # Explicit isolated-development anonymous mode: still enforces upload_guard + malware scan gate!
    scan = scan_uploaded_bytes(validated.raw_bytes, settings, scanner=scanner)
    if scan.status != "clean":
        raise QuarantinedFileError("Uploaded file was quarantined because malware scanning could not confirm it is clean.")

    text, method, _ = extract_text_from_bytes(validated.raw_bytes, validated.ext, settings)
    if not text.strip():
        raise ValidationRejectedError(
            "No text was found. The document may be blank, image quality may be low, or OCR may not be able to read it.",
            code="no_text_found",
            status_code=422,
        )
    return {
        "id": uuid.uuid4().hex,
        "filename": validated.original_filename,
        "file_type": validated.ext.lstrip(".").upper(),
        "size_bytes": validated.size_bytes,
        "extraction_method": method,
        "extracted_at": utc_now().isoformat(),
        "text": text[:200_000],
        "truncated": len(text) > 200_000,
        "fields": extract_fields(text, validated.original_filename),
    }


@legacy_router.get("/analytics/health")
def legacy_analytics_health(request: Request) -> dict[str, object]:
    settings = get_settings_from_request(request)
    return {
        "available": True,
        "configured": True,
        "engine": "Deterministic Pandas + Sandboxed DuckDB",
        "model": "none (deterministic)",
        "external_ai_enabled": settings.allow_external_ai,
        "supported_files": [".csv", ".xlsx"],
        "message": "Ready (deterministic Pandas and AST-validated read-only DuckDB).",
    }


@legacy_router.post("/analyze")
async def legacy_analyze(
    request: Request,
    file: UploadFile = File(...),
    question: str = "Summarize this dataset and identify useful patterns.",
    sql: str | None = None,
    actor: AuthContext = Depends(get_legacy_actor),
    db: Session = Depends(get_db_session),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> dict[str, Any]:
    settings = get_settings_from_request(request)
    if not question or not question.strip():
        raise ValidationRejectedError("Enter a question about your dataset.", code="invalid_question", status_code=400)
    if len(question) > 1000:
        raise ValidationRejectedError("Question must be 1,000 characters or fewer.", code="invalid_question", status_code=400)

    validated = await validate_upload_file(file, settings)
    if validated.ext not in {".csv", ".xlsx"}:
        raise ValidationRejectedError("AI analytics currently accepts CSV and XLSX datasets.", code="unsupported_file_type", status_code=415)

    scan = scan_uploaded_bytes(validated.raw_bytes, settings, scanner=scanner)
    if scan.status != "clean":
        raise QuarantinedFileError("Uploaded dataset was quarantined because malware scanning could not confirm it is clean.")

    result = analyze_tabular_bytes(
        validated.raw_bytes,
        validated.ext,
        validated.original_filename,
        question,
        settings,
        sql_query=sql,
    )
    if not actor.is_anonymous_legacy:
        record_audit_event(
            db,
            event_type="analytics.legacy_analyzed",
            resource_type="dataset",
            org_id=auth_org_id(actor),
            actor_user_id=actor.user_id,
            outcome="success",
            ip_address=get_client_ip(request),
            details={"ext": validated.ext},
        )
    return result


def auth_org_id(actor: AuthContext) -> uuid.UUID | None:
    return None if actor.is_anonymous_legacy else actor.org_id


@legacy_router.post("/export/json")
async def legacy_export_json(
    payload: dict[str, Any],
    _: AuthContext = Depends(get_legacy_actor),
) -> StreamingResponse:
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(content.encode("utf-8")) > 2 * 1024 * 1024:
        raise ValidationRejectedError("Export payload exceeds 2 MB limit.", code="payload_too_large", status_code=413)
    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="extracted-data.json"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@legacy_router.post("/export/csv")
async def legacy_export_csv(
    payload: dict[str, Any],
    _: AuthContext = Depends(get_legacy_actor),
) -> StreamingResponse:
    fields = payload.get("fields", {})
    if not isinstance(fields, dict):
        raise ValidationRejectedError("Payload 'fields' must be a JSON object.", code="invalid_payload", status_code=400)
    csv_bytes = export_fields_to_csv_bytes(fields)
    if len(csv_bytes) > 2 * 1024 * 1024:
        raise ValidationRejectedError("Export payload exceeds 2 MB limit.", code="payload_too_large", status_code=413)
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="extracted-fields.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
