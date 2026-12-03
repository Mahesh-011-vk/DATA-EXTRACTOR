from __future__ import annotations

from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.document import Document, DocumentVersion, DuplicateCandidate
from tests.conftest import login_as


def test_cross_department_and_cross_org_isolation(test_env) -> None:
    app, _, session_factory, _ = test_env
    eng1, eng1_csrf = login_as(app, "eng1@acme.com")
    hr1, hr1_csrf = login_as(app, "hr1@acme.com")
    rival_admin, _ = login_as(app, "admin@rival.com")

    upload_res = eng1.post(
        "/api/v1/documents",
        data={"classification_level": "department"},
        files={"file": ("eng_roadmap.txt", b"Confidential engineering roadmap 2026.", "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["id"]

    # HR employee in same org cannot see, read, download, or delete ENG doc
    assert hr1.get("/api/v1/documents").json()["total"] == 0
    assert hr1.get(f"/api/v1/documents/{doc_id}").status_code == 403
    assert hr1.get(f"/api/v1/documents/{doc_id}/download").status_code == 403
    assert hr1.delete(f"/api/v1/documents/{doc_id}", headers={"X-CSRF-Token": hr1_csrf}).status_code == 403

    # System admin in Rival Corp cannot read Acme Corp doc
    assert rival_admin.get("/api/v1/documents").json()["total"] == 0
    assert rival_admin.get(f"/api/v1/documents/{doc_id}").status_code == 403

    with session_factory() as db:
        denied = list(db.scalars(select(AuditLog).where(AuditLog.event_type == "document.read.denied")).all())
        assert len(denied) >= 2


def test_user_level_confidential_isolation_and_policy_grant(test_env) -> None:
    app, _, _, world = test_env
    eng1, eng1_csrf = login_as(app, "eng1@acme.com")
    eng2, _ = login_as(app, "eng2@acme.com")

    res = eng1.post(
        "/api/v1/documents",
        data={"classification_level": "confidential"},
        files={"file": ("secret_comp.txt", b"Private salary memo $250,000.00", "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert res.status_code == 201
    doc_id = res.json()["id"]

    # Another user in the SAME department is blocked on confidential doc
    assert eng2.get(f"/api/v1/documents/{doc_id}").status_code == 403
    assert eng2.get(f"/api/v1/documents/{doc_id}/download").status_code == 403

    # Owner grants explicit read policy to eng2
    grant = eng1.post(
        f"/api/v1/documents/{doc_id}/policies",
        json={"principal_type": "user", "principal_id": str(world.emp_eng_2.id), "permission": "read"},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert grant.status_code == 201

    assert eng2.get(f"/api/v1/documents/{doc_id}").status_code == 200
    dl = eng2.get(f"/api/v1/documents/{doc_id}/download")
    assert dl.status_code == 200
    assert b"Private salary memo" in dl.content


def test_immutable_versions_exact_dedup_and_complete_deletion(test_env) -> None:
    app, _, session_factory, _ = test_env
    eng1, eng1_csrf = login_as(app, "eng1@acme.com")
    storage = app.state.storage_backend

    payload = b"Master Contract v1\ncontact@vendor.com\n$10,000.00"
    r1 = eng1.post(
        "/api/v1/documents",
        files={"file": ("contract.txt", payload, "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert r1.status_code == 201
    doc_id = r1.json()["id"]

    # Upload identical second document -> flagged in DuplicateCandidate, original kept
    r_dup = eng1.post(
        "/api/v1/documents",
        files={"file": ("contract_copy.txt", payload, "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert r_dup.status_code == 201
    dup_doc_id = r_dup.json()["id"]

    # Upload v2 of first document -> immutable version_number=2
    r_v2 = eng1.post(
        f"/api/v1/documents/{doc_id}/versions",
        files={"file": ("contract_v2.txt", b"Master Contract v2 updated $15,000.00", "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert r_v2.status_code == 201
    assert r_v2.json()["current_version"]["version_number"] == 2

    versions_res = eng1.get(f"/api/v1/documents/{doc_id}/versions")
    assert len(versions_res.json()) == 2

    with session_factory() as db:
        dups = list(db.scalars(select(DuplicateCandidate)).all())
        assert len(dups) == 1
        assert dups[0].match_type == "exact_sha256"
        import uuid

        storage_keys = list(
            db.scalars(
                select(DocumentVersion.storage_key).where(DocumentVersion.document_id == uuid.UUID(doc_id))
            ).all()
        )
        assert len(storage_keys) == 2
        for key in storage_keys:
            assert storage.exists(key)

    # Complete deletion removes DB records AND private storage bytes
    del_res = eng1.delete(f"/api/v1/documents/{doc_id}", headers={"X-CSRF-Token": eng1_csrf})
    assert del_res.status_code == 200
    for key in storage_keys:
        assert not storage.exists(key)

    assert eng1.get(f"/api/v1/documents/{doc_id}").status_code == 404
    # Duplicate doc remains unaffected
    assert eng1.get(f"/api/v1/documents/{dup_doc_id}").status_code == 200

    with session_factory() as db:
        del_audit = db.scalars(select(AuditLog).where(AuditLog.event_type == "document.deleted")).first()
        assert del_audit is not None
        assert "Master Contract" not in str(del_audit.details_json)
        remaining = db.scalars(select(Document).where(Document.id == uuid.UUID(doc_id))).first()
        assert remaining is None
