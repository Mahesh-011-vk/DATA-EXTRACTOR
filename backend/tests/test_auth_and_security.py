from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import utc_now
from app.models.audit import AuditLog
from app.models.auth import UserSession
from app.services.auth_service import create_password_reset_token
from tests.conftest import login_as


def test_unauthenticated_requests_are_rejected_and_audited(test_env) -> None:
    app, _, session_factory, _ = test_env
    client = TestClient(app)

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/documents").status_code == 401
    assert client.post("/api/extract", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 401
    assert client.post("/api/export/csv", json={"fields": {"a": "b"}}).status_code == 401
    assert client.post("/api/export/json", json={"a": "b"}).status_code == 401
    assert client.post("/api/analyze", files={"file": ("a.csv", b"x,y\n1,2\n", "text/csv")}).status_code == 401

    with session_factory() as db:
        denied_events = list(db.scalars(select(AuditLog).where(AuditLog.outcome == "denied")).all())
        assert len(denied_events) >= 5


def test_csrf_required_for_state_changing_authenticated_requests(test_env) -> None:
    app, _, session_factory, _ = test_env
    client, csrf_token = login_as(app, "eng1@acme.com")

    # Missing CSRF header on upload -> 403
    res_no_csrf = client.post(
        "/api/v1/documents",
        files={"file": ("note.txt", b"Quarterly report contents", "text/plain")},
    )
    assert res_no_csrf.status_code == 403

    # Wrong CSRF header on logout -> 403
    res_bad_csrf = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong-token"})
    assert res_bad_csrf.status_code == 403

    # Valid CSRF succeeds
    res_ok = client.post(
        "/api/v1/documents",
        files={"file": ("note.txt", b"Quarterly report contents", "text/plain")},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert res_ok.status_code == 201

    with session_factory() as db:
        csrf_events = list(db.scalars(select(AuditLog).where(AuditLog.event_type == "auth.csrf.denied")).all())
        assert len(csrf_events) == 2


def test_session_revocation_and_expiration(test_env) -> None:
    app, _, session_factory, world = test_env
    client, csrf = login_as(app, "eng1@acme.com")

    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    # After logout, cookie is rejected
    assert client.get("/api/v1/auth/me").status_code == 401

    # Expired session rejection
    client2, _ = login_as(app, "eng1@acme.com")
    with session_factory() as db:
        sess = db.scalars(
            select(UserSession).where(UserSession.user_id == world.emp_eng_1.id, UserSession.revoked_at.is_(None))
        ).first()
        assert sess is not None
        sess.expires_at = utc_now() - timedelta(minutes=1)
        db.add(sess)
        db.commit()

    res_expired = client2.get("/api/v1/auth/me")
    assert res_expired.status_code == 401
    assert res_expired.json()["error"]["code"] == "session_expired"


def test_login_rate_limit_and_account_lockout(test_env) -> None:
    app, settings, session_factory, _ = test_env
    client = TestClient(app)

    for idx in range(settings.login_rate_limit_max_attempts):
        res = client.post("/api/v1/auth/login", json={"email": "eng1@acme.com", "password": f"WrongPass!{idx}"})
        assert res.status_code == 401

    # Exceeding rate limit triggers 429
    res_limited = client.post("/api/v1/auth/login", json={"email": "eng1@acme.com", "password": "StrongPass1234!"})
    assert res_limited.status_code == 429

    # Reset rate limiter to verify DB lockout still holds
    app.state.rate_limiter.reset()
    res_locked = client.post("/api/v1/auth/login", json={"email": "eng1@acme.com", "password": "StrongPass1234!"})
    assert res_locked.status_code == 401

    with session_factory() as db:
        locked_events = list(db.scalars(select(AuditLog).where(AuditLog.event_type == "auth.login.locked")).all())
        assert len(locked_events) == 1


def test_password_reset_updates_hash_and_revokes_active_sessions(test_env) -> None:
    app, settings, session_factory, _ = test_env
    active_client, _ = login_as(app, "eng2@acme.com")
    assert active_client.get("/api/v1/auth/me").status_code == 200

    with session_factory() as db:
        raw_reset = create_password_reset_token(
            db, settings, app.state.rate_limiter, email="eng2@acme.com", ip_address="127.0.0.1"
        )
        assert raw_reset is not None

    anon = TestClient(app)
    res_confirm = anon.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": raw_reset, "new_password": "BrandNewStrongPass99!"},
    )
    assert res_confirm.status_code == 200

    # Prior session was revoked
    assert active_client.get("/api/v1/auth/me").status_code == 401

    # Old password fails, new password succeeds
    assert anon.post("/api/v1/auth/login", json={"email": "eng2@acme.com", "password": "StrongPass1234!"}).status_code == 401
    assert anon.post("/api/v1/auth/login", json={"email": "eng2@acme.com", "password": "BrandNewStrongPass99!"}).status_code == 200


def test_role_boundaries_for_auditor_and_dept_admin(test_env) -> None:
    app, _, _, world = test_env
    auditor_client, auditor_csrf = login_as(app, "auditor@acme.com")
    dept_client, dept_csrf = login_as(app, "deptadmin@acme.com")

    # Auditor can view audit logs but cannot upload documents
    assert auditor_client.get("/api/v1/admin/audit-logs").status_code == 200
    assert (
        auditor_client.post(
            "/api/v1/documents",
            files={"file": ("a.txt", b"hello", "text/plain")},
            headers={"X-CSRF-Token": auditor_csrf},
        ).status_code
        == 403
    )

    # Department admin cannot create system_admin or user in HR department
    assert (
        dept_client.post(
            "/api/v1/admin/users",
            json={
                "email": "evil@acme.com",
                "full_name": "Evil Admin",
                "password": "ValidPassword123!",
                "role_name": "system_admin",
                "department_id": str(world.dept_eng.id),
            },
            headers={"X-CSRF-Token": dept_csrf},
        ).status_code
        == 403
    )
    assert (
        dept_client.post(
            "/api/v1/admin/users",
            json={
                "email": "cross@acme.com",
                "full_name": "Cross Dept",
                "password": "ValidPassword123!",
                "role_name": "employee",
                "department_id": str(world.dept_hr.id),
            },
            headers={"X-CSRF-Token": dept_csrf},
        ).status_code
        == 403
    )


def test_instant_random_workspace_creation_and_tenant_isolation(test_env) -> None:
    app, settings, _, _ = test_env

    denied_client = TestClient(app)
    assert denied_client.post("/api/v1/auth/workspace-access").status_code == 403
    assert denied_client.get("/api/v1/health/live").json()["instant_workspace_enabled"] is False

    settings.allow_instant_workspace = True
    try:
        assert denied_client.get("/api/v1/health/live").json()["instant_workspace_enabled"] is True

        ws1_client = TestClient(app)
        ws1_res = ws1_client.post("/api/v1/auth/workspace-access")
        assert ws1_res.status_code == 200
        ws1_data = ws1_res.json()
        assert ws1_data["user"]["organization_name"].startswith("Workspace ")
        ws1_csrf = ws1_data["csrf_token"]

        upload = ws1_client.post(
            "/api/v1/documents",
            files={"file": ("ws1-secret.txt", b"Isolated workspace note", "text/plain")},
            headers={"X-CSRF-Token": ws1_csrf},
        )
        assert upload.status_code == 201
        ws1_doc_id = upload.json()["id"]

        ws2_client = TestClient(app)
        ws2_res = ws2_client.post("/api/v1/auth/workspace-access")
        assert ws2_res.status_code == 200
        assert ws2_res.json()["user"]["org_id"] != ws1_data["user"]["org_id"]
        assert ws2_client.get("/api/v1/documents").json()["total"] == 0
        assert ws2_client.get(f"/api/v1/documents/{ws1_doc_id}").status_code in {403, 404}
    finally:
        settings.allow_instant_workspace = False
