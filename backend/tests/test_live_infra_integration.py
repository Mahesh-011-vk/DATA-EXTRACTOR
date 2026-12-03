from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest
import redis
from sqlalchemy import create_engine, text

from app.core.security import hash_password
from app.models.auth import Department, Organization, Role, RoleName, User
from app.models.document import Document, DocumentAccessPolicy, DocumentVersion
from app.models.ingestion import DocumentChunk, EmbeddingRecord
from app.services.malware import ClamAVScanner
from app.workers.celery_app import health_ping

EICAR_BYTES = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Live PostgreSQL TEST_DATABASE_URL is not configured.",
)
def test_live_postgres_schema_indexes_and_persistence() -> None:
    db_url = os.environ["TEST_DATABASE_URL"]
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_bin = backend_dir / ".venv" / "bin" / "alembic"
    env = {**os.environ, "DATABASE_URL": db_url}
    subprocess.run([str(alembic_bin), "upgrade", "head"], cwd=str(backend_dir), env=env, check=True)

    engine = create_engine(db_url)
    expected_tables = {
        "organizations",
        "departments",
        "roles",
        "groups",
        "group_memberships",
        "users",
        "user_sessions",
        "password_reset_tokens",
        "documents",
        "document_versions",
        "document_access_policies",
        "document_metadata",
        "duplicate_candidates",
        "ingestion_jobs",
        "document_chunks",
        "embedding_records",
        "search_history",
        "conversations",
        "chat_messages",
        "audit_logs",
    }

    with engine.connect() as conn:
        trans = conn.begin()
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert expected_tables.issubset(tables)

        role_names = {row[0] for row in conn.execute(text("SELECT name FROM roles")).fetchall()}
        assert role_names == {r.value for r in RoleName}

        indexes = {
            row[0]: row[1]
            for row in conn.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert "USING gin" in indexes["ix_chunks_content_tsv"]
        assert "USING hnsw" in indexes["ix_embeddings_hnsw_cosine"]

        dim_type = conn.execute(
            text(
                "SELECT format_type(a.atttypid, a.atttypmod) "
                "FROM pg_attribute a JOIN pg_class c ON a.attrelid = c.oid "
                "WHERE c.relname = 'embedding_records' AND a.attname = 'embedding'"
            )
        ).scalar_one()
        assert dim_type == "vector(1024)"

        # Verify document, version, chunk, 1024-d embedding, and ACL persistence roundtrip
        from sqlalchemy.orm import Session

        with Session(bind=conn) as db:
            org = Organization(name="Live PG Org", slug=f"pg-org-{uuid.uuid4().hex[:8]}")
            db.add(org)
            db.flush()
            dept = Department(org_id=org.id, name="Security", code="SEC")
            db.add(dept)
            db.flush()
            role = db.query(Role).filter(Role.name == RoleName.EMPLOYEE.value).one()
            user = User(
                org_id=org.id,
                department_id=dept.id,
                role_id=role.id,
                email=f"pg_{uuid.uuid4().hex[:8]}@example.com",
                full_name="PG Tester",
                password_hash=hash_password("PostgresVerifyPass123!"),
            )
            db.add(user)
            db.flush()
            doc = Document(
                org_id=org.id,
                department_id=dept.id,
                owner_id=user.id,
                title="PG Verify",
                original_filename="verify.txt",
            )
            db.add(doc)
            db.flush()
            ver = DocumentVersion(
                document_id=doc.id,
                org_id=org.id,
                version_number=1,
                original_filename="verify.txt",
                detected_mime="text/plain",
                file_ext=".txt",
                size_bytes=12,
                sha256_hash="0" * 64,
                storage_key=f"{org.id}/{doc.id}/v1.bin",
                storage_backend="local",
                malware_scan_status="clean",
                processing_status="extracted",
                created_by=user.id,
            )
            db.add(ver)
            db.flush()
            doc.current_version_id = ver.id
            policy = DocumentAccessPolicy(
                document_id=doc.id,
                principal_type="department",
                principal_id=dept.id,
                permission="read",
                granted_by=user.id,
            )
            chunk = DocumentChunk(
                org_id=org.id,
                document_id=doc.id,
                document_version_id=ver.id,
                chunk_index=0,
                content="Verification clause content",
                metadata_json={},
            )
            db.add_all([policy, chunk])
            db.flush()
            emb = EmbeddingRecord(
                chunk_id=chunk.id,
                org_id=org.id,
                document_id=doc.id,
                document_version_id=ver.id,
                embedding_model="bge-m3",
                embedding_version="v1",
                dimensions=1024,
                embedding=[0.01] * 1024,
            )
            db.add(emb)
            db.flush()
            assert db.get(EmbeddingRecord, emb.id) is not None
            db.rollback()
        if trans.is_active:
            trans.rollback()
    engine.dispose()


@pytest.mark.skipif(
    not os.getenv("TEST_REDIS_URL"),
    reason="Live Redis TEST_REDIS_URL is not configured.",
)
def test_live_redis_and_celery_worker_lifecycle() -> None:
    import signal
    import time

    redis_url = os.environ["TEST_REDIS_URL"]
    client = redis.Redis.from_url(redis_url, socket_connect_timeout=2.0, socket_timeout=2.0)
    assert client.ping() is True
    assert health_ping() == "pong"

    backend_dir = Path(__file__).resolve().parents[1]
    celery_bin = backend_dir / ".venv" / "bin" / "celery"
    worker_name = f"test_worker_{uuid.uuid4().hex[:6]}@localhost"
    env = {**os.environ, "REDIS_URL": redis_url, "CELERY_TASK_ALWAYS_EAGER": "false"}
    if os.getenv("TEST_DATABASE_URL"):
        env["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

    # Start a real Celery worker process connected to native Redis
    proc = subprocess.Popen(
        [
            str(celery_bin),
            "-A",
            "tests.celery_test_worker",
            "worker",
            "--loglevel=INFO",
            "--pool=solo",
            "-n",
            worker_name,
        ],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        from app.workers.celery_app import celery_app, db_health_ping
        from tests.celery_test_worker import always_fail, retry_then_succeed

        celery_app.conf.broker_url = redis_url
        celery_app.conf.result_backend = redis_url

        # 1. Verify worker responds to control ping
        ready = False
        for _ in range(30):
            if proc.poll() is not None:
                break
            pong = celery_app.control.ping(destination=[worker_name], timeout=1.0)
            if pong:
                ready = True
                break
            time.sleep(0.3)
        assert ready, "Celery worker did not become ready in time."

        # 2. Execute real task via Redis broker -> result backend
        ping_res = health_ping.apply_async().get(timeout=10)
        assert ping_res == "pong"

        # 2b. Verify worker accesses PostgreSQL + pgvector when TEST_DATABASE_URL is configured
        if os.getenv("TEST_DATABASE_URL"):
            db_res = db_health_ping.apply_async().get(timeout=10)
            assert db_res["status"] == "ok"
            assert db_res["dialect"] == "postgresql"
            assert db_res["pgvector"] is True

        # 3. Verify retry -> succeed behavior
        retry_res = retry_then_succeed.apply_async(args=[uuid.uuid4().hex]).get(timeout=10)
        assert retry_res == "ok_after_2_attempts"

        # 4. Verify failure behavior propagates exception cleanly
        fail_async = always_fail.apply_async()
        with pytest.raises(ValueError, match="intentional terminal failure"):
            fail_async.get(timeout=10)
        assert fail_async.state == "FAILURE"
    finally:
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0, f"Celery worker exited unexpectedly ({proc.returncode}):\n{out}"


@pytest.mark.skipif(
    not os.getenv("TEST_CLAMAV_HOST"),
    reason="Live ClamAV daemon TEST_CLAMAV_HOST is not configured.",
)
def test_live_clamav_daemon_clean_and_eicar(test_env) -> None:
    from tests.conftest import login_as

    host = os.environ["TEST_CLAMAV_HOST"]
    port = int(os.getenv("TEST_CLAMAV_PORT", "3310"))
    scanner = ClamAVScanner(host=host, port=port, timeout_seconds=10.0)
    assert scanner.ping()["status"] == "ok"
    assert scanner.scan_bytes(b"Safe test content").status == "clean"
    eicar_res = scanner.scan_bytes(EICAR_BYTES)
    assert eicar_res.status == "infected"
    assert "Eicar" in (eicar_res.signature or "")

    # End-to-end API upload wired directly to live native ClamAV daemon
    app, _, _, _ = test_env
    app.state.malware_scanner = scanner
    client, csrf = login_as(app, "eng1@acme.com")

    clean_res = client.post(
        "/api/v1/documents",
        files={"file": ("clean.txt", b"Quarterly report for finance@acme.com", "text/plain")},
        headers={"X-CSRF-Token": csrf},
    )
    assert clean_res.status_code == 201
    assert clean_res.json()["current_version"]["malware_scan_status"] == "clean"

    eicar_upload = client.post(
        "/api/v1/documents",
        files={"file": ("eicar.txt", EICAR_BYTES, "text/plain")},
        headers={"X-CSRF-Token": csrf},
    )
    assert eicar_upload.status_code == 423
