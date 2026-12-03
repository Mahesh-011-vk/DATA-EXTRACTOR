from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import build_engine
from app.main import create_app
from app.models.auth import Department, Group, GroupMembership, Organization, Role, RoleName, User
from app.services.malware import MalwareScanner, ScanResult
from app.services.storage import LocalPrivateStorage


class StubMalwareScanner(MalwareScanner):
    def __init__(self, status: str = "clean", detail: str = "stub_ok", signature: str | None = None) -> None:
        self.status = status
        self.detail = detail
        self.signature = signature

    def scan_bytes(self, data: bytes) -> ScanResult:
        return ScanResult(status=self.status, engine="stub", detail=self.detail, signature=self.signature)  # type: ignore[arg-type]

    def ping(self) -> dict[str, object]:
        if self.status == "clean":
            return {"status": "ok", "engine": "stub"}
        return {"status": "unavailable", "engine": "stub", "detail": self.detail}


@dataclass
class SeedWorld:
    org_a: Organization
    org_b: Organization
    dept_eng: Department
    dept_hr: Department
    admin: User
    dept_admin_eng: User
    doc_manager_eng: User
    emp_eng_1: User
    emp_eng_2: User
    emp_hr: User
    auditor: User
    other_org_admin: User
    shared_group: Group


@pytest.fixture()
def test_env(tmp_path: Path):
    db_file = tmp_path / "test_stage1.db"
    storage_dir = tmp_path / "private_storage"
    upload_dir = tmp_path / "tmp_uploads"
    settings = Settings(
        _env_file=None,
        app_env="test",
        secret_key="test-secret-key-at-least-32-chars-long-ok",
        database_url=f"sqlite+pysqlite:///{db_file}",
        local_storage_root=storage_dir,
        upload_dir=upload_dir,
        malware_scan_policy="quarantine_if_unavailable",
        allow_anonymous_legacy_extract=False,
        session_cookie_secure=False,
        allow_external_ai=False,
    )
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Seed roles cleanly matching migration 0001
    with session_factory() as db:
        for name in [r.value for r in RoleName]:
            if db.scalars(select(Role).where(Role.name == name)).first() is None:
                db.add(Role(id=uuid.uuid5(uuid.NAMESPACE_DNS, f"data-extractor.role.{name}"), name=name, description=name, permissions_json=[]))
        db.commit()

        roles = {r.name: r for r in db.scalars(select(Role)).all()}
        org_a = Organization(name="Acme Corp", slug="acme")
        org_b = Organization(name="Rival Corp", slug="rival")
        db.add_all([org_a, org_b])
        db.flush()

        dept_eng = Department(org_id=org_a.id, name="Engineering", code="ENG")
        dept_hr = Department(org_id=org_a.id, name="Human Resources", code="HR")
        db.add_all([dept_eng, dept_hr])
        db.flush()

        pw = hash_password("StrongPass1234!", min_length=12)
        admin = User(org_id=org_a.id, department_id=dept_eng.id, role_id=roles["system_admin"].id, email="admin@acme.com", full_name="Admin", password_hash=pw)
        dept_admin_eng = User(org_id=org_a.id, department_id=dept_eng.id, role_id=roles["department_admin"].id, email="deptadmin@acme.com", full_name="Dept Admin", password_hash=pw)
        doc_manager_eng = User(org_id=org_a.id, department_id=dept_eng.id, role_id=roles["document_manager"].id, email="docmgr@acme.com", full_name="Doc Mgr", password_hash=pw)
        emp_eng_1 = User(org_id=org_a.id, department_id=dept_eng.id, role_id=roles["employee"].id, email="eng1@acme.com", full_name="Eng One", password_hash=pw)
        emp_eng_2 = User(org_id=org_a.id, department_id=dept_eng.id, role_id=roles["employee"].id, email="eng2@acme.com", full_name="Eng Two", password_hash=pw)
        emp_hr = User(org_id=org_a.id, department_id=dept_hr.id, role_id=roles["employee"].id, email="hr1@acme.com", full_name="HR One", password_hash=pw)
        auditor = User(org_id=org_a.id, department_id=None, role_id=roles["read_only_auditor"].id, email="auditor@acme.com", full_name="Auditor", password_hash=pw)
        other_org_admin = User(org_id=org_b.id, department_id=None, role_id=roles["system_admin"].id, email="admin@rival.com", full_name="Rival Admin", password_hash=pw)
        db.add_all([admin, dept_admin_eng, doc_manager_eng, emp_eng_1, emp_eng_2, emp_hr, auditor, other_org_admin])
        db.flush()

        shared_group = Group(org_id=org_a.id, department_id=dept_eng.id, name="Audit Committee")
        db.add(shared_group)
        db.flush()
        db.add(GroupMembership(group_id=shared_group.id, user_id=emp_hr.id))
        db.commit()

        world = SeedWorld(
            org_a=org_a,
            org_b=org_b,
            dept_eng=dept_eng,
            dept_hr=dept_hr,
            admin=admin,
            dept_admin_eng=dept_admin_eng,
            doc_manager_eng=doc_manager_eng,
            emp_eng_1=emp_eng_1,
            emp_eng_2=emp_eng_2,
            emp_hr=emp_hr,
            auditor=auditor,
            other_org_admin=other_org_admin,
            shared_group=shared_group,
        )

    app = create_app(settings)
    app.state.session_factory = session_factory
    app.state.storage_backend = LocalPrivateStorage(storage_dir)
    app.state.malware_scanner = StubMalwareScanner(status="clean")
    app.state.rate_limiter = SlidingWindowRateLimiter(redis_url=None)

    yield app, settings, session_factory, world
    engine.dispose()


def login_as(app, email: str, password: str = "StrongPass1234!") -> tuple[TestClient, str]:
    client = TestClient(app)
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    csrf_token = res.json()["csrf_token"]
    return client, csrf_token
