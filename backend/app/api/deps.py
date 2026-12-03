from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationDeniedError
from app.core.rate_limit import SlidingWindowRateLimiter, get_rate_limiter
from app.db.session import get_db
from app.models.auth import Organization, Role, RoleName
from app.repositories.document_repo import AuthContext
from app.services.ai_providers import (
    EmbeddingProvider,
    LLMProvider,
    RerankerProvider,
    get_embedding_provider,
    get_llm_provider,
    get_reranker_provider,
)
from app.services.audit_service import record_audit_event
from app.services.auth_service import resolve_session_context, verify_csrf_token
from app.services.malware import ClamAVScanner, MalwareScanner
from app.services.storage import StorageBackend, get_storage_backend


def get_client_ip(request: Request) -> str | None:
    settings = get_settings_from_request(request)
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_settings_from_request(request: Request) -> Settings:
    override = getattr(request.app.state, "settings", None)
    return override if isinstance(override, Settings) else get_settings()


def get_db_session(request: Request):  # type: ignore[no-untyped-def]
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        yield from get_db()
        return
    session = factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_storage(request: Request) -> StorageBackend:
    override = getattr(request.app.state, "storage_backend", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return get_storage_backend(get_settings_from_request(request))


def get_malware_scanner(request: Request) -> MalwareScanner:
    override = getattr(request.app.state, "malware_scanner", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    settings = get_settings_from_request(request)
    return ClamAVScanner(
        host=settings.clamav_host,
        port=settings.clamav_port,
        timeout_seconds=settings.clamav_timeout_seconds,
    )


def get_limiter(request: Request) -> SlidingWindowRateLimiter:
    override = getattr(request.app.state, "rate_limiter", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return get_rate_limiter(get_settings_from_request(request))


def get_embedding_provider_dep(request: Request) -> EmbeddingProvider:
    override = getattr(request.app.state, "embedding_provider", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return get_embedding_provider(get_settings_from_request(request))


def get_llm_provider_dep(request: Request) -> LLMProvider:
    override = getattr(request.app.state, "llm_provider", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return get_llm_provider(get_settings_from_request(request))


def get_reranker_provider_dep(request: Request) -> RerankerProvider:
    override = getattr(request.app.state, "reranker_provider", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return get_reranker_provider(get_settings_from_request(request))


def get_current_user(
    request: Request,
    db: Session = Depends(get_db_session),
) -> AuthContext:
    settings = get_settings_from_request(request)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        return resolve_session_context(db, raw_token)
    except AuthenticationError:
        record_audit_event(
            db,
            event_type="auth.unauthenticated_access",
            resource_type="endpoint",
            resource_id=request.url.path,
            outcome="denied",
            ip_address=get_client_ip(request),
        )
        raise


def get_current_user_with_csrf(
    request: Request,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> AuthContext:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        verify_csrf_token(db, auth, request.headers.get("X-CSRF-Token"), get_client_ip(request))
    return auth


def require_roles(*allowed_roles: RoleName):  # type: ignore[no-untyped-def]
    allowed = {r.value for r in allowed_roles}

    def _checker(
        request: Request,
        auth: AuthContext = Depends(get_current_user_with_csrf),
        db: Session = Depends(get_db_session),
    ) -> AuthContext:
        if auth.role_name not in allowed:
            record_audit_event(
                db,
                event_type="auth.role_denied",
                resource_type="endpoint",
                resource_id=request.url.path,
                org_id=auth.org_id,
                actor_user_id=auth.user_id,
                outcome="denied",
                ip_address=get_client_ip(request),
                details={"required_roles": sorted(allowed), "actual_role": auth.role_name},
            )
            raise AuthorizationDeniedError("Insufficient role permissions for this operation.")
        return auth

    return _checker


def get_legacy_actor(
    request: Request,
    db: Session = Depends(get_db_session),
) -> AuthContext:
    """
    Enforce Decision 4: legacy endpoints require authentication by default.
    Anonymous access is only allowed in explicit isolated development/test configuration.
    """
    settings = get_settings_from_request(request)
    raw_token = request.cookies.get(settings.session_cookie_name)
    if raw_token:
        auth = resolve_session_context(db, raw_token)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            verify_csrf_token(db, auth, request.headers.get("X-CSRF-Token"), get_client_ip(request))
        return auth

    if settings.allow_anonymous_legacy_extract and not settings.is_production_like:
        # Anonymous isolated-development mode only; never persisted as an enterprise org record.
        role = db.scalars(select(Role).where(Role.name == RoleName.EMPLOYEE.value)).first()
        org = db.scalars(select(Organization)).first()
        return AuthContext(
            user_id=uuid.UUID(int=0),
            org_id=org.id if org else uuid.UUID(int=0),
            department_id=None,
            role_id=role.id if role else uuid.UUID(int=0),
            role_name=RoleName.EMPLOYEE.value,
            group_ids=(),
            email="anonymous-local-dev@localhost",
            full_name="Anonymous Local Dev",
            is_anonymous_legacy=True,
        )

    record_audit_event(
        db,
        event_type="auth.legacy_unauthenticated_denied",
        resource_type="endpoint",
        resource_id=request.url.path,
        outcome="denied",
        ip_address=get_client_ip(request),
    )
    raise AuthenticationError("Authentication required. Set ALLOW_ANONYMOUS_LEGACY_EXTRACT=true only for isolated local development.")
