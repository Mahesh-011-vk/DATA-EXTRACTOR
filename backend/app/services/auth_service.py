from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.core.config import Settings
from app.core.exceptions import AuthenticationError, AuthorizationDeniedError, ValidationRejectedError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import (
    constant_time_compare,
    expiry_from_now,
    generate_opaque_token,
    hash_password,
    hash_token,
    utc_now,
    verify_password,
)
from app.models.auth import Department, GroupMembership, Organization, PasswordResetToken, Role, RoleName, User, UserSession
from app.repositories.document_repo import AuthContext
from app.services.audit_service import record_audit_event


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def authenticate_user(
    db: Session,
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
    *,
    email: str,
    password: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    normalized_email = email.strip().lower()
    rate_limiter.check(
        f"login:ip:{ip_address or 'unknown'}",
        settings.login_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )
    rate_limiter.check(
        f"login:email:{normalized_email}",
        settings.login_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )

    user = db.scalars(
        select(User).options(joinedload(User.role)).where(User.email == normalized_email)
    ).first()

    if user is None or not user.is_active:
        record_audit_event(
            db,
            event_type="auth.login.failed",
            resource_type="user",
            outcome="denied",
            ip_address=ip_address,
            details={"reason": "unknown_or_inactive_user"},
        )
        raise AuthenticationError("Invalid email or password.")

    now = utc_now()
    if user.locked_until is not None and ensure_utc(user.locked_until) > now:
        record_audit_event(
            db,
            event_type="auth.login.locked",
            resource_type="user",
            resource_id=str(user.id),
            org_id=user.org_id,
            actor_user_id=user.id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthenticationError("Account temporarily locked due to repeated failed attempts.")

    valid, needs_rehash = verify_password(password, user.password_hash)
    if not valid:
        user.failed_login_count += 1
        if user.failed_login_count >= settings.account_lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.account_lockout_minutes)
        db.add(user)
        record_audit_event(
            db,
            event_type="auth.login.failed",
            resource_type="user",
            resource_id=str(user.id),
            org_id=user.org_id,
            actor_user_id=user.id,
            outcome="denied",
            ip_address=ip_address,
            details={"failed_login_count": user.failed_login_count},
        )
        raise AuthenticationError("Invalid email or password.")

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash:
        user.password_hash = hash_password(password, min_length=settings.min_password_length)

    raw_session_token = generate_opaque_token(32)
    raw_csrf_token = generate_opaque_token(24)
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_session_token),
        csrf_token_hash=hash_token(raw_csrf_token),
        ip_address=ip_address,
        user_agent=(user_agent or "")[:512] or None,
        expires_at=expiry_from_now(settings.session_ttl_minutes),
    )
    db.add(user)
    db.add(session)
    db.flush()
    record_audit_event(
        db,
        event_type="auth.login.success",
        resource_type="user_session",
        resource_id=str(session.id),
        org_id=user.org_id,
        actor_user_id=user.id,
        outcome="success",
        ip_address=ip_address,
        commit=True,
    )
    return user, raw_session_token, raw_csrf_token


def create_instant_workspace_session(
    db: Session,
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
    *,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str, str]:
    """Create a fresh, tenant-isolated random workspace and issue an authenticated session."""
    if not settings.allow_instant_workspace:
        raise AuthorizationDeniedError("Instant random workspace access is disabled.")

    rate_limiter.check(
        f"workspace:ip:{ip_address or 'unknown'}",
        max_attempts=20,
        window_seconds=300,
    )

    workspace_code = secrets.token_hex(4).upper()
    slug = f"ws-{workspace_code.lower()}"
    email = f"guest-{workspace_code.lower()}@workspace.local"

    org = Organization(name=f"Workspace {workspace_code}", slug=slug)
    db.add(org)
    db.flush()

    dept = Department(org_id=org.id, name="General Workspace", code="GEN")
    db.add(dept)
    db.flush()

    role = get_role_by_name(db, RoleName.SYSTEM_ADMIN.value)
    user = User(
        org_id=org.id,
        department_id=dept.id,
        role_id=role.id,
        email=email,
        full_name=f"Workspace {workspace_code}",
        password_hash=hash_password(secrets.token_urlsafe(32), min_length=settings.min_password_length),
        last_login_at=utc_now(),
    )
    db.add(user)
    db.flush()
    user.role = role

    raw_session_token = generate_opaque_token(32)
    raw_csrf_token = generate_opaque_token(24)
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_session_token),
        csrf_token_hash=hash_token(raw_csrf_token),
        ip_address=ip_address,
        user_agent=(user_agent or "")[:512] or None,
        expires_at=expiry_from_now(settings.session_ttl_minutes),
    )
    db.add(session)
    db.flush()
    record_audit_event(
        db,
        event_type="auth.workspace.created",
        resource_type="user_session",
        resource_id=str(session.id),
        org_id=org.id,
        actor_user_id=user.id,
        outcome="success",
        ip_address=ip_address,
        details={"workspace_slug": slug},
        commit=True,
    )
    return user, raw_session_token, raw_csrf_token


def resolve_session_context(db: Session, raw_session_token: str | None) -> AuthContext:
    if not raw_session_token:
        raise AuthenticationError("Authentication required.")

    token_digest = hash_token(raw_session_token)
    session = db.scalars(
        select(UserSession).where(UserSession.token_hash == token_digest)
    ).first()
    if session is None or session.revoked_at is not None:
        raise AuthenticationError("Session is invalid or revoked.")

    if ensure_utc(session.expires_at) <= utc_now():
        raise AuthenticationError("Session has expired.", code="session_expired")

    user = db.scalars(
        select(User).options(joinedload(User.role)).where(User.id == session.user_id)
    ).first()
    if user is None or not user.is_active:
        raise AuthenticationError("User account is inactive.")

    group_ids = tuple(
        db.scalars(select(GroupMembership.group_id).where(GroupMembership.user_id == user.id)).all()
    )
    return AuthContext(
        user_id=user.id,
        org_id=user.org_id,
        department_id=user.department_id,
        role_id=user.role_id,
        role_name=user.role.name,
        group_ids=group_ids,
        email=user.email,
        full_name=user.full_name,
        session_id=session.id,
        csrf_token_hash=session.csrf_token_hash,
    )


def verify_csrf_token(db: Session, auth: AuthContext, header_token: str | None, ip_address: str | None) -> None:
    if auth.is_anonymous_legacy:
        return
    if not auth.csrf_token_hash or not header_token:
        record_audit_event(
            db,
            event_type="auth.csrf.denied",
            resource_type="user_session",
            resource_id=str(auth.session_id) if auth.session_id else None,
            org_id=auth.org_id,
            actor_user_id=auth.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("Missing CSRF protection token.")
    if not constant_time_compare(hash_token(header_token), auth.csrf_token_hash):
        record_audit_event(
            db,
            event_type="auth.csrf.denied",
            resource_type="user_session",
            resource_id=str(auth.session_id) if auth.session_id else None,
            org_id=auth.org_id,
            actor_user_id=auth.user_id,
            outcome="denied",
            ip_address=ip_address,
        )
        raise AuthorizationDeniedError("Invalid CSRF protection token.")


def revoke_session(db: Session, auth: AuthContext, ip_address: str | None) -> None:
    if auth.session_id is None:
        return
    session = db.get(UserSession, auth.session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = utc_now()
        db.add(session)
    record_audit_event(
        db,
        event_type="auth.logout",
        resource_type="user_session",
        resource_id=str(auth.session_id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=ip_address,
    )


def create_password_reset_token(
    db: Session,
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
    *,
    email: str,
    ip_address: str | None,
) -> str | None:
    normalized_email = email.strip().lower()
    rate_limiter.check(f"pwreset:ip:{ip_address or 'unknown'}", 5, 300)
    rate_limiter.check(f"pwreset:email:{normalized_email}", 3, 300)
    user = db.scalars(select(User).where(User.email == normalized_email, User.is_active.is_(True))).first()
    if user is None:
        return None
    raw_token = generate_opaque_token(32)
    reset_record = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=expiry_from_now(settings.password_reset_ttl_minutes),
    )
    db.add(reset_record)
    record_audit_event(
        db,
        event_type="auth.password_reset.requested",
        resource_type="user",
        resource_id=str(user.id),
        org_id=user.org_id,
        actor_user_id=user.id,
        outcome="success",
        ip_address=ip_address,
    )
    return raw_token


def confirm_password_reset(
    db: Session,
    settings: Settings,
    *,
    raw_token: str,
    new_password: str,
    ip_address: str | None,
) -> None:
    token_row = db.scalars(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(raw_token))
    ).first()
    if token_row is None or token_row.used_at is not None or ensure_utc(token_row.expires_at) <= utc_now():
        raise ValidationRejectedError("Password reset token is invalid or expired.", code="invalid_reset_token", status_code=400)

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        raise ValidationRejectedError("User account is unavailable.", code="invalid_reset_token", status_code=400)

    user.password_hash = hash_password(new_password, min_length=settings.min_password_length)
    user.failed_login_count = 0
    user.locked_until = None
    token_row.used_at = utc_now()
    # Revoke all active sessions after password reset.
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )
    db.add(user)
    db.add(token_row)
    record_audit_event(
        db,
        event_type="auth.password_reset.completed",
        resource_type="user",
        resource_id=str(user.id),
        org_id=user.org_id,
        actor_user_id=user.id,
        outcome="success",
        ip_address=ip_address,
    )


def get_role_by_name(db: Session, role_name: str) -> Role:
    role = db.scalars(select(Role).where(Role.name == role_name)).first()
    if role is None:
        raise ValidationRejectedError(f"Unknown role '{role_name}'.", code="unknown_role", status_code=400)
    return role
