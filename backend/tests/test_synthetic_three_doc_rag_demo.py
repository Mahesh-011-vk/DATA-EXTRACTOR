from __future__ import annotations

import os
import uuid
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import hash_password
from app.main import create_app
from app.models.auth import Department, Organization, Role, RoleName, User
from app.services.ai_providers import (
    OllamaChatProvider,
    OllamaEmbeddingProvider,
    check_ollama_health,
    get_reranker_provider,
)
from app.services.indexing import run_ingestion_job
from app.services.malware import ClamAVScanner
from app.services.storage import LocalPrivateStorage


def _ollama_models_ready() -> bool:
    probe = check_ollama_health(Settings(_env_file=None))
    return (
        probe.get("status") == "ok"
        and bool(probe.get("embedding_model_installed"))
        and bool(probe.get("chat_model_installed"))
    )


def _build_two_page_contract_pdf() -> bytes:
    """Create a 2-page synthetic contract PDF where Page 1 exceeds one chunk so Page 2 keeps page_start=2."""
    doc = fitz.open()
    p1 = doc.new_page(width=612, height=792)
    filler_clauses = "\n".join(
        f"Clause 1.{idx}: Standard operational governance, onboarding milestones, quarterly billing review, "
        f"service audit logs, data residency controls, and vendor coordination obligations apply for Period {idx}."
        for idx in range(1, 24)
    )
    p1.insert_text(
        (45, 55),
        (
            "1. Master Supplier Contract\n"
            "Contract Identifier: CTR-2026-ALPHA-9\n"
            "Vendor: Alpha Cloud Systems Ltd\n"
            "Annual Platform Fee: USD 45,000\n"
            "Standard Payment Terms: Invoices are payable within 30 days (NET-30).\n"
            f"{filler_clauses}"
        ),
        fontsize=10,
    )
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text(
        (50, 70),
        (
            "2. Service Level & Termination Schedule\n"
            "Priority-1 Incident Target: Initial response within 15 minutes.\n"
            "Termination Notice Requirement: 60 days advance written notice.\n"
            "Escalation Desk Reference: ESC-ALPHA-99"
        ),
        fontsize=12,
    )
    out = doc.tobytes()
    doc.close()
    return out


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_CLAMAV_HOST") or not _ollama_models_ready(),
    reason="Requires live PostgreSQL TEST_DATABASE_URL, ClamAV TEST_CLAMAV_HOST, and local bge-m3 + qwen3.5:4b models.",
)
def test_synthetic_three_document_enterprise_rag_demonstration(tmp_path: Path) -> None:
    """
    Isolated three-document Enterprise RAG demonstration (rolled back in a savepoint):
    1. Single-document question answering with source + page 2 citation
    2. Cross-document comparison citing both source agreements
    3. Exact identifier retrieval (CTR-2026-ALPHA-9 / ADD-ALPHA-2026-B)
    4. Unanswerable question rejection
    5. Unauthorized confidential document exclusion
    6. Conversation persistence across subsequent fresh login
    7. Immediate document permission revocation on search, chat, download, and citations
    """
    db_url = os.environ["TEST_DATABASE_URL"]
    clam_host = os.environ["TEST_CLAMAV_HOST"]
    clam_port = int(os.getenv("TEST_CLAMAV_PORT", "3310"))
    storage_dir = tmp_path / "three_doc_demo_storage"

    settings = Settings(
        _env_file=None,
        app_env="test",
        secret_key="three-doc-demo-isolation-secret-key-min-32-chars",
        database_url=db_url,
        local_storage_root=storage_dir,
        upload_dir=tmp_path / "three_doc_demo_uploads",
        clamav_host=clam_host,
        clamav_port=clam_port,
        malware_scan_policy="clamav",
        session_cookie_secure=False,
        allow_external_ai=False,
        ollama_embedding_model="bge-m3",
        ollama_chat_model="qwen3.5:4b",
        ollama_chat_thinking=False,
        ollama_timeout_seconds=90.0,
        rag_reranker_enabled=False,
    )

    engine = create_engine(db_url)
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            session_factory = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
            storage = LocalPrivateStorage(storage_dir)
            embedder = OllamaEmbeddingProvider(settings)
            llm = OllamaChatProvider(settings)

            with session_factory() as db:
                roles = {r.name: r for r in db.scalars(select(Role)).all()}
                if RoleName.EMPLOYEE.value not in roles:
                    pytest.skip("Roles table must be migrated first.")
                org = Organization(name="Demo Corp Isolated", slug=f"demo-3doc-{uuid.uuid4().hex[:6]}")
                db.add(org)
                db.flush()
                dept = Department(org_id=org.id, name="Procurement", code="PROC")
                db.add(dept)
                db.flush()

                pw = hash_password("DemoStrongPass123!", min_length=12)
                owner = User(
                    org_id=org.id,
                    department_id=dept.id,
                    role_id=roles[RoleName.SYSTEM_ADMIN.value].id,
                    email=f"owner-{uuid.uuid4().hex[:6]}@demo.test",
                    full_name="Demo Owner",
                    password_hash=pw,
                )
                employee = User(
                    org_id=org.id,
                    department_id=dept.id,
                    role_id=roles[RoleName.EMPLOYEE.value].id,
                    email=f"emp-{uuid.uuid4().hex[:6]}@demo.test",
                    full_name="Demo Employee",
                    password_hash=pw,
                )
                db.add_all([owner, employee])
                db.commit()

            app = create_app(settings)
            app.state.session_factory = session_factory
            app.state.storage_backend = storage
            app.state.malware_scanner = ClamAVScanner(host=clam_host, port=clam_port, timeout_seconds=10.0)
            app.state.rate_limiter = SlidingWindowRateLimiter(redis_url=None)
            app.state.embedding_provider = embedder
            app.state.llm_provider = llm
            app.state.reranker_provider = get_reranker_provider(settings)

            def _login(email: str) -> tuple[TestClient, str]:
                c = TestClient(app)
                r = c.post("/api/v1/auth/login", json={"email": email, "password": "DemoStrongPass123!"})
                assert r.status_code == 200, r.text
                return c, r.json()["csrf_token"]

            owner_cli, owner_csrf = _login(owner.email)
            emp_cli, emp_csrf = _login(employee.email)

            def _upload_and_index(
                filename: str, payload: bytes, mime: str, classification: str, title: str
            ) -> uuid.UUID:
                up = owner_cli.post(
                    "/api/v1/documents",
                    headers={"X-CSRF-Token": owner_csrf},
                    files={"file": (filename, payload, mime)},
                    data={"title": title, "classification_level": classification},
                )
                assert up.status_code == 201, up.text
                did = uuid.UUID(up.json()["id"])
                jid = uuid.UUID(up.json()["latest_ingestion_job"]["id"])
                with session_factory() as db:
                    finished = run_ingestion_job(
                        db, job_id=jid, settings=settings, storage=storage, embedding_provider=embedder
                    )
                    assert finished.status == "indexed", finished.error_detail
                return did

            # Synthetic 3-Document Corpus (isolated to temporary savepoint & tmp_path storage)
            doc1_contract_id = _upload_and_index(
                "alpha_vendor_contract.pdf",
                _build_two_page_contract_pdf(),
                "application/pdf",
                "public_internal",
                "Alpha Vendor Contract",
            )
            doc2_addendum_id = _upload_and_index(
                "alpha_security_addendum.txt",
                (
                    b"Addendum Reference: ADD-ALPHA-2026-B\n"
                    b"Modifies Contract CTR-2026-ALPHA-9:\n"
                    b"Revised Payment Terms: Net 45 days (NET-45).\n"
                    b"Updated Priority-1 Incident Target: 10 minutes.\n"
                    b"Security Compliance: Annual SOC 2 Type II audit report required."
                ),
                "text/plain",
                "public_internal",
                "Alpha Security Addendum",
            )
            doc3_conf_id = _upload_and_index(
                "executive_comp_confidential.txt",
                (
                    b"Confidential Record Reference: EXEC-COMP-2026-Z\n"
                    b"Approved Executive Retention Pool Budget: USD 920,000.\n"
                    b"Strictly restricted to authorized board reviewers."
                ),
                "text/plain",
                "confidential",
                "Executive Compensation Confidential",
            )

            # Demo 1 & 4: Single-document question answering + Page 2 citation
            single = emp_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_csrf},
                json={
                    "question": "What termination notice days and escalation desk reference apply in Alpha Vendor Contract?",
                    "filters": {"document_ids": [str(doc1_contract_id)]},
                },
            )
            assert single.status_code == 200, single.text
            single_json = single.json()
            assert single_json["grounded"] is True
            assert "60" in single_json["answer"] and "ESC-ALPHA-99" in single_json["answer"]
            assert any(
                uuid.UUID(c["document_id"]) == doc1_contract_id and c["page_start"] == 2
                for c in single_json["citations"]
            )

            # Demo 2: Cross-document comparison citing both doc1 & doc2
            compare = emp_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_csrf},
                json={
                    "question": "Compare the payment terms and Priority-1 incident targets between Alpha Vendor Contract and Alpha Security Addendum.",
                    "filters": {"document_ids": [str(doc1_contract_id), str(doc2_addendum_id)]},
                },
            )
            assert compare.status_code == 200, compare.text
            cmp_json = compare.json()
            assert cmp_json["grounded"] is True
            assert ("30" in cmp_json["answer"] and "45" in cmp_json["answer"]) or (
                "15" in cmp_json["answer"] and "10" in cmp_json["answer"]
            )
            cited_cmp_docs = {uuid.UUID(c["document_id"]) for c in cmp_json["citations"]}
            assert {doc1_contract_id, doc2_addendum_id}.issubset(cited_cmp_docs)

            # Demo 3: Exact identifier retrieval via Hybrid Search
            s_ctr = emp_cli.post(
                "/api/v1/search",
                headers={"X-CSRF-Token": emp_csrf},
                json={"query": "CTR-2026-ALPHA-9", "mode": "hybrid"},
            )
            assert s_ctr.status_code == 200
            assert any(
                uuid.UUID(h["document_id"]) == doc1_contract_id and h["page_start"] == 1
                for h in s_ctr.json()["results"]
            )

            s_add = emp_cli.post(
                "/api/v1/search",
                headers={"X-CSRF-Token": emp_csrf},
                json={"query": "ADD-ALPHA-2026-B", "mode": "hybrid"},
            )
            assert s_add.status_code == 200
            assert any(uuid.UUID(h["document_id"]) == doc2_addendum_id for h in s_add.json()["results"])

            # Demo 5: Unanswerable question rejection
            unanswerable = emp_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_csrf},
                json={"question": "What is the employee cafeteria bicycle reimbursement allowance?"},
            )
            assert unanswerable.status_code == 200
            assert unanswerable.json()["grounded"] is False
            assert unanswerable.json()["citations"] == []

            # Demo 6: Unauthorized confidential document exclusion before grant
            s_denied = emp_cli.post(
                "/api/v1/search",
                headers={"X-CSRF-Token": emp_csrf},
                json={"query": "EXEC-COMP-2026-Z executive retention pool budget", "mode": "hybrid"},
            )
            assert s_denied.status_code == 200
            assert all(uuid.UUID(h["document_id"]) != doc3_conf_id for h in s_denied.json()["results"])

            chat_denied = emp_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_csrf},
                json={"question": "What is the EXEC-COMP-2026-Z executive retention pool budget?"},
            )
            assert chat_denied.status_code == 200
            assert chat_denied.json()["grounded"] is False
            assert chat_denied.json()["citations"] == []

            # Demo 7 + Requirement 9 & 10: Grant ACL -> Ask & persist -> Verify fresh login -> Revoke -> Immediate exclusion & redaction
            pol = owner_cli.post(
                f"/api/v1/documents/{doc3_conf_id}/policies",
                headers={"X-CSRF-Token": owner_csrf},
                json={"principal_type": "user", "principal_id": str(employee.id), "permission": "read"},
            )
            assert pol.status_code == 201, pol.text
            pol_id = pol.json()["id"]

            granted_chat = emp_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_csrf},
                json={"question": "What USD budget is specified under EXEC-COMP-2026-Z?"},
            )
            assert granted_chat.status_code == 200
            granted_json = granted_chat.json()
            assert granted_json["grounded"] is True
            assert "920" in granted_json["answer"].replace(",", "")
            assert any(uuid.UUID(c["document_id"]) == doc3_conf_id for c in granted_json["citations"])
            conv_id = granted_json["conversation_id"]

            # Fresh subsequent login sees persisted conversation & citations
            emp_fresh_cli, emp_fresh_csrf = _login(employee.email)
            conv_list = emp_fresh_cli.get("/api/v1/conversations")
            assert conv_list.status_code == 200
            assert any(c["id"] == conv_id for c in conv_list.json())
            persisted = emp_fresh_cli.get(f"/api/v1/conversations/{conv_id}")
            assert persisted.status_code == 200
            asst_msgs = [m for m in persisted.json()["messages"] if m["role"] == "assistant"]
            assert asst_msgs and any(c["accessible"] is True for c in asst_msgs[0]["citations"])

            # Revoke ACL -> immediate enforcement across retrieval, download, chat, and persisted citations
            assert (
                owner_cli.delete(
                    f"/api/v1/documents/{doc3_conf_id}/policies/{pol_id}",
                    headers={"X-CSRF-Token": owner_csrf},
                ).status_code
                == 200
            )
            assert emp_fresh_cli.get(f"/api/v1/documents/{doc3_conf_id}").status_code == 403
            s_after_revoke = emp_fresh_cli.post(
                "/api/v1/search",
                headers={"X-CSRF-Token": emp_fresh_csrf},
                json={"query": "EXEC-COMP-2026-Z", "mode": "hybrid"},
            )
            assert s_after_revoke.status_code == 200
            assert all(uuid.UUID(h["document_id"]) != doc3_conf_id for h in s_after_revoke.json()["results"])

            c_after_revoke = emp_fresh_cli.post(
                "/api/v1/chat",
                headers={"X-CSRF-Token": emp_fresh_csrf},
                json={"question": "What USD budget is specified under EXEC-COMP-2026-Z?"},
            )
            assert c_after_revoke.status_code == 200
            assert c_after_revoke.json()["grounded"] is False
            assert c_after_revoke.json()["citations"] == []

            redacted_conv = emp_fresh_cli.get(f"/api/v1/conversations/{conv_id}")
            assert redacted_conv.status_code == 200
            redacted_asst = [m for m in redacted_conv.json()["messages"] if m["role"] == "assistant"]
            assert redacted_asst and all(
                c["accessible"] is False and c["document_id"] is None for c in redacted_asst[0]["citations"]
            )
        finally:
            trans.rollback()
    engine.dispose()
