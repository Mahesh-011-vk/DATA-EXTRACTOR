from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger, request_id_var
from app.models.audit import AuditLog

logger = get_logger(__name__)

_FORBIDDEN_AUDIT_KEYS = re.compile(
    r"(password|secret|token|cookie|api[_-]?key|extracted_text|raw_text|raw_bytes|content)",
    re.IGNORECASE,
)


def _sanitize_audit_details(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    clean: dict[str, Any] = {}
    for k, v in details.items():
        if _FORBIDDEN_AUDIT_KEYS.search(str(k)):
            clean[k] = "[REDACTED]"
        elif isinstance(v, dict):
            clean[k] = _sanitize_audit_details(v)
        elif isinstance(v, (str, int, float, bool)) or v is None:
            clean[k] = v[:500] if isinstance(v, str) else v
        else:
            clean[k] = str(v)[:500]
    return clean


def record_audit_event(
    db: Session,
    *,
    event_type: str,
    resource_type: str,
    outcome: str,
    org_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    resource_id: str | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditLog:
    """Persist a sanitized security/lifecycle audit event."""
    sanitized = _sanitize_audit_details(details)
    entry = AuditLog(
        org_id=org_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        ip_address=ip_address,
        request_id=request_id_var.get("-"),
        details_json=sanitized,
    )
    db.add(entry)
    if commit:
        db.commit()
    else:
        db.flush()
    logger.info(
        "audit_event",
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        org_id=str(org_id) if org_id else None,
        actor_user_id=str(actor_user_id) if actor_user_id else None,
    )
    return entry
