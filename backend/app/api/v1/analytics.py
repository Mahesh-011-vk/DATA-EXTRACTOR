from __future__ import annotations

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_current_user_with_csrf,
    get_db_session,
    get_malware_scanner,
    get_settings_from_request,
)
from app.core.exceptions import QuarantinedFileError, ValidationRejectedError
from app.repositories.document_repo import AuthContext
from app.services.analytics import analyze_tabular_bytes
from app.services.audit_service import record_audit_event
from app.services.malware import MalwareScanner, scan_uploaded_bytes
from app.services.upload_guard import validate_upload_file

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/health")
def analytics_health_v1(request: Request) -> dict[str, object]:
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


@router.post("/dataset")
async def analyze_dataset_v1(
    request: Request,
    file: UploadFile = File(...),
    question: str = "Summarize this dataset and identify useful patterns.",
    sql: str | None = None,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    scanner: MalwareScanner = Depends(get_malware_scanner),
) -> dict[str, object]:
    settings = get_settings_from_request(request)
    if not question or not question.strip():
        raise ValidationRejectedError("Enter a question about your dataset.", code="invalid_question", status_code=400)
    if len(question) > 1000:
        raise ValidationRejectedError("Question must be 1,000 characters or fewer.", code="invalid_question", status_code=400)

    validated = await validate_upload_file(file, settings)
    if validated.ext not in {".csv", ".xlsx"}:
        raise ValidationRejectedError(
            "AI analytics currently accepts CSV and XLSX datasets.",
            code="unsupported_file_type",
            status_code=415,
        )

    scan = scan_uploaded_bytes(validated.raw_bytes, settings, scanner=scanner)
    if scan.status != "clean":
        record_audit_event(
            db,
            event_type="analytics.upload.quarantined",
            resource_type="dataset",
            org_id=auth.org_id,
            actor_user_id=auth.user_id,
            outcome="quarantined",
            ip_address=get_client_ip(request),
            details={"detail": scan.detail},
        )
        raise QuarantinedFileError("Uploaded dataset failed malware verification and was blocked.")

    result = analyze_tabular_bytes(
        validated.raw_bytes,
        validated.ext,
        validated.original_filename,
        question,
        settings,
        sql_query=sql,
    )
    record_audit_event(
        db,
        event_type="analytics.dataset.analyzed",
        resource_type="dataset",
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"ext": validated.ext, "sql_used": bool(sql and sql.strip())},
    )
    return result
