from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_current_user,
    get_current_user_with_csrf,
    get_db_session,
    get_limiter,
    get_settings_from_request,
)
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.auth import Department, Organization, User
from app.repositories.document_repo import AuthContext
from app.schemas.auth import (
    AuthSessionResponse,
    LoginRequest,
    MessageResponse,
    PasswordResetConfirmBody,
    PasswordResetRequestBody,
    UserPreferencesResponse,
    UserPreferencesUpdateRequest,
    UserProfileResponse,
)
from app.services.audit_service import record_audit_event
from app.services.auth_service import (
    authenticate_user,
    confirm_password_reset,
    create_instant_workspace_session,
    create_password_reset_token,
    revoke_session,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _build_user_profile(db: Session, user: User, role_name: str) -> UserProfileResponse:
    org = db.get(Organization, user.org_id)
    dept = db.get(Department, user.department_id) if user.department_id else None
    prefs = dict(user.preferences_json) if isinstance(user.preferences_json, dict) else {}
    return UserProfileResponse(
        id=user.id,
        org_id=user.org_id,
        department_id=user.department_id,
        role=role_name,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        organization_name=org.name if org else None,
        organization_slug=org.slug if org else None,
        department_name=dept.name if dept else None,
        department_code=dept.code if dept else None,
        preferences=prefs,
    )


def _set_auth_cookies(
    response: Response,
    *,
    session_cookie_name: str,
    csrf_cookie_name: str,
    raw_session: str,
    raw_csrf: str,
    max_age: int,
    secure: bool,
    samesite: str,
) -> None:
    response.set_cookie(
        key=session_cookie_name,
        value=raw_session,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite=samesite,  # type: ignore[arg-type]
        path="/",
    )
    response.set_cookie(
        key=csrf_cookie_name,
        value=raw_csrf,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite=samesite,  # type: ignore[arg-type]
        path="/",
    )


@router.post("/login", response_model=AuthSessionResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_limiter),
) -> AuthSessionResponse:
    settings = get_settings_from_request(request)
    user, raw_session, raw_csrf = authenticate_user(
        db,
        settings,
        rate_limiter,
        email=payload.email,
        password=payload.password,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_auth_cookies(
        response,
        session_cookie_name=settings.session_cookie_name,
        csrf_cookie_name=settings.csrf_cookie_name,
        raw_session=raw_session,
        raw_csrf=raw_csrf,
        max_age=settings.session_ttl_minutes * 60,
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,
    )
    return AuthSessionResponse(
        user=_build_user_profile(db, user, user.role.name),
        csrf_token=raw_csrf,
    )


@router.post("/workspace-access", response_model=AuthSessionResponse)
def workspace_access(
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_limiter),
) -> AuthSessionResponse:
    """Provision an isolated random workspace and issue an authenticated session cookie."""
    settings = get_settings_from_request(request)
    user, raw_session, raw_csrf = create_instant_workspace_session(
        db,
        settings,
        rate_limiter,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    _set_auth_cookies(
        response,
        session_cookie_name=settings.session_cookie_name,
        csrf_cookie_name=settings.csrf_cookie_name,
        raw_session=raw_session,
        raw_csrf=raw_csrf,
        max_age=settings.session_ttl_minutes * 60,
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,
    )
    return AuthSessionResponse(
        user=_build_user_profile(db, user, user.role.name),
        csrf_token=raw_csrf,
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> MessageResponse:
    settings = get_settings_from_request(request)
    revoke_session(db, auth, get_client_ip(request))
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
    response.delete_cookie(
        settings.csrf_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=False,
        samesite=settings.session_cookie_samesite,
    )
    response.headers["Clear-Site-Data"] = '"cookies"'
    return MessageResponse(message="Logged out.")


@router.get("/me", response_model=UserProfileResponse)
def me(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> UserProfileResponse:
    user = db.get(User, auth.user_id)
    if user is not None:
        return _build_user_profile(db, user, auth.role_name)
    org = db.get(Organization, auth.org_id)
    dept = db.get(Department, auth.department_id) if auth.department_id else None
    return UserProfileResponse(
        id=auth.user_id,
        org_id=auth.org_id,
        department_id=auth.department_id,
        role=auth.role_name,
        email=auth.email,
        full_name=auth.full_name,
        is_active=True,
        organization_name=org.name if org else None,
        organization_slug=org.slug if org else None,
        department_name=dept.name if dept else None,
        department_code=dept.code if dept else None,
        preferences={},
    )


@router.get("/preferences", response_model=UserPreferencesResponse)
def get_user_preferences(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> UserPreferencesResponse:
    user = db.get(User, auth.user_id)
    prefs = dict(user.preferences_json) if user and isinstance(user.preferences_json, dict) else {}
    return UserPreferencesResponse(preferences=prefs)


@router.patch("/preferences", response_model=UserPreferencesResponse)
def update_user_preferences(
    payload: UserPreferencesUpdateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> UserPreferencesResponse:
    user = db.get(User, auth.user_id)
    if user is None:
        return UserPreferencesResponse(preferences={})
    prefs = dict(user.preferences_json) if isinstance(user.preferences_json, dict) else {}
    updates = payload.model_dump(exclude_none=True)
    prefs.update(updates)
    user.preferences_json = prefs
    db.add(user)
    record_audit_event(
        db,
        event_type="auth.preferences.updated",
        resource_type="user",
        resource_id=str(auth.user_id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"keys": sorted(updates.keys())},
    )
    return UserPreferencesResponse(preferences=prefs)


@router.post("/password-reset/request", response_model=MessageResponse)
def request_password_reset_endpoint(
    payload: PasswordResetRequestBody,
    request: Request,
    db: Session = Depends(get_db_session),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_limiter),
) -> MessageResponse:
    settings = get_settings_from_request(request)
    create_password_reset_token(
        db,
        settings,
        rate_limiter,
        email=payload.email,
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="If the account exists, a password reset token has been issued.")


@router.post("/password-reset/confirm", response_model=MessageResponse)
def confirm_password_reset_endpoint(
    payload: PasswordResetConfirmBody,
    request: Request,
    db: Session = Depends(get_db_session),
) -> MessageResponse:
    settings = get_settings_from_request(request)
    confirm_password_reset(
        db,
        settings,
        raw_token=payload.token,
        new_password=payload.new_password,
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Password updated and existing sessions revoked.")
