from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.exceptions import ProviderNotConfiguredError, ValidationRejectedError
from app.db.base import Base
from app.db.session import normalize_database_url
from app.services.ai_providers import (
    OpenAICompatibleChatProvider,
    OpenAICompatibleEmbeddingProvider,
    check_ai_health,
    get_embedding_provider,
    get_llm_provider,
)
from app.services.extraction import extract_structured_segments
from app.services.malware import scan_uploaded_bytes
from app.services.storage import PostgresBlobStorage, get_storage_backend


def _valid_prod_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "production",
        "secret_key": "p" * 48,
        "session_cookie_secure": True,
        "malware_scan_policy": "upload_guard_only",
        "storage_backend": "postgres",
        "serverless_sync_ingestion": True,
        "ai_provider": "external_openai",
        "embedding_provider": "external_openai",
        "allow_external_ai": True,
        "external_ai_base_url": "https://gateway.example.com",
        "external_ai_api_key": "tok_test_123456",
        "database_url": "sqlite:///:memory:",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_postgres_blob_storage_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "blobs.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    settings = _valid_prod_settings(database_url=f"sqlite:///{db_file}")
    monkeypatch.setattr("app.db.session.get_session_factory", lambda _settings=None: factory)

    storage = get_storage_backend(settings)
    assert isinstance(storage, PostgresBlobStorage)
    assert storage.backend_name == "postgres"
    assert storage.health_check() == {"status": "ok", "backend": "postgres"}

    key = "org1/doc1/ver1/payload.bin"
    payload = b"hello-postgres-blob"
    storage.put_bytes(key, payload)
    assert storage.exists(key) is True
    assert storage.get_bytes(key) == payload

    storage.put_bytes(key, b"updated-blob")
    assert storage.get_bytes(key) == b"updated-blob"

    storage.delete(key)
    assert storage.exists(key) is False
    engine.dispose()


def test_pure_python_csv_and_xlsx_extraction() -> None:
    settings = Settings(app_env="test")
    csv_raw = "department,budget,notes\nFinance,12000,Q4 cap\nEngineering,45000,Cloud\n".encode("utf-8")
    csv_res = extract_structured_segments(csv_raw, ".csv", settings)
    assert csv_res.method == "CSV parser"
    assert len(csv_res.segments) == 1
    assert csv_res.segments[0].element_type == "spreadsheet_rows"
    assert csv_res.segments[0].table_headers == ["department", "budget", "notes"]
    assert "| Finance | 12000 | Q4 cap |" in csv_res.segments[0].content

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Summary"
    ws.append(["vendor", "amount"])
    ws.append(["Acme Corp", 950])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)

    xlsx_res = extract_structured_segments(xlsx_buf.getvalue(), ".xlsx", settings)
    assert xlsx_res.method == "OpenPyXL Excel parser"
    assert xlsx_res.page_count == 1
    assert len(xlsx_res.segments) == 1
    assert xlsx_res.segments[0].sheet_name == "Summary"
    assert "| Acme Corp | 950 |" in xlsx_res.segments[0].content


def test_upload_guard_only_and_database_url_normalization() -> None:
    prod_settings = _valid_prod_settings()
    scan = scan_uploaded_bytes(b"%PDF-1.7\nhello", prod_settings)
    assert scan.status == "clean"
    assert scan.engine == "upload_guard_only"

    assert (
        normalize_database_url("postgres://user:pass@ep-host.aws.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-host.aws.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://user:pass@ep-host.aws.neon.tech/neondb")
        == "postgresql+psycopg://user:pass@ep-host.aws.neon.tech/neondb"
    )


def test_external_ai_security_gate_and_openai_compatible_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="ALLOW_EXTERNAL_AI"):
        Settings(
            app_env="production",
            secret_key="x" * 48,
            session_cookie_secure=True,
            ai_provider="external_openai",
            embedding_provider="external_openai",
            allow_external_ai=False,
        )

    settings = _valid_prod_settings(
        external_embedding_model="Qwen/Qwen3-Embedding-0.6B",
        external_chat_model="qwen/qwen3-8b",
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer tok_test_123456"
        if request.url.path == "/v1/embeddings":
            body = json.loads(request.content.decode("utf-8"))
            inputs = body["input"]
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": idx, "embedding": [0.01] * 1024}
                        for idx, _ in enumerate(inputs)
                    ],
                    "model": body["model"],
                },
            )
        if request.url.path == "/v1/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [{"message": {"content": '{"answer":"ok","grounded":true}'}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8},
                },
            )
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "Qwen/Qwen3-Embedding-0.6B"}, {"id": "qwen/qwen3-8b"}]},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    real_httpx_client = httpx.Client

    def _patched_client(*args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = transport
        return real_httpx_client(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.services.ai_providers.httpx.Client", _patched_client)

    emb = get_embedding_provider(settings)
    llm = get_llm_provider(settings)
    assert isinstance(emb, OpenAICompatibleEmbeddingProvider)
    assert isinstance(llm, OpenAICompatibleChatProvider)

    emb_res = emb.embed_texts(["first passage", "second passage"])
    assert len(emb_res.vectors) == 2
    assert len(emb_res.vectors[0]) == 1024

    chat_res = llm.generate_chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert '"grounded":true' in chat_res.content

    health = check_ai_health(settings)
    assert health["status"] == "ok"
    assert health["embedding_model_installed"] is True
    assert health["chat_model_installed"] is True

    # Ensure 402 billing/quota error raises explicit ProviderNotConfiguredError cleanly without faking answers
    def _payment_required(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": "payment_required"})

    monkeypatch.setattr(
        "app.services.ai_providers.httpx.Client",
        lambda *a, **kw: real_httpx_client(*a, **{**kw, "transport": httpx.MockTransport(_payment_required)}),  # type: ignore[arg-type]
    )
    with pytest.raises(ProviderNotConfiguredError, match="HTTP 402"):
        llm.generate_chat([{"role": "user", "content": "hi"}])

    # Ensure dimension mismatch raises ValidationRejectedError
    def _wrong_dim(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    monkeypatch.setattr(
        "app.services.ai_providers.httpx.Client",
        lambda *a, **kw: real_httpx_client(*a, **{**kw, "transport": httpx.MockTransport(_wrong_dim)}),  # type: ignore[arg-type]
    )
    with pytest.raises(ValidationRejectedError, match="dimension mismatch"):
        emb.embed_texts(["wrong dims"])

    # Ensure Gemini OpenAI-compat endpoint + dimensions=1024 resolves exact /v1beta/openai/embeddings path
    captured_bodies: list[dict[str, object]] = []
    captured_urls: list[str] = []

    def _gemini_handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.02] * 1024}]})

    gemini_settings = _valid_prod_settings(
        external_ai_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        external_embedding_model="gemini-embedding-001",
    )
    gemini_emb = OpenAICompatibleEmbeddingProvider(gemini_settings)
    monkeypatch.setattr(
        "app.services.ai_providers.httpx.Client",
        lambda *a, **kw: real_httpx_client(*a, **{**kw, "transport": httpx.MockTransport(_gemini_handler)}),  # type: ignore[arg-type]
    )
    gemini_res = gemini_emb.embed_texts(["gemini dimension check"])
    assert len(gemini_res.vectors[0]) == 1024
    assert captured_bodies[0].get("dimensions") == 1024
    assert captured_urls[0] == "https://generativelanguage.googleapis.com/v1beta/openai/embeddings"


def test_external_embedding_model_used_in_semantic_retrieval(test_env) -> None:
    import uuid

    from app.models.document import Document, DocumentVersion
    from app.repositories.document_repo import AuthContext
    from app.services.ai_providers import EmbeddingBatchResult, EmbeddingProvider
    from app.services.indexing import create_or_get_ingestion_job, run_ingestion_job
    from app.services.retrieval import RetrievalFilters, execute_authorized_search
    from app.services.storage import LocalPrivateStorage, build_storage_key

    _, base_settings, session_factory, world = test_env
    settings = base_settings.model_copy(
        update={
            "ai_provider": "external_openai",
            "embedding_provider": "external_openai",
            "allow_external_ai": True,
            "external_ai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "external_ai_api_key": "tok_test_123456",
            "external_embedding_model": "gemini-embedding-001",
            "external_chat_model": "gemini-2.5-flash",
        }
    )
    assert settings.active_embedding_model == "gemini-embedding-001"
    assert settings.active_chat_model == "gemini-2.5-flash"

    class _FakeGeminiEmb(EmbeddingProvider):
        model_name = "gemini-embedding-001"
        model_version = "v1"
        dimensions = 1024

        def embed_texts(self, texts: list[str]) -> EmbeddingBatchResult:
            return EmbeddingBatchResult(
                vectors=[[1.0] + [0.0] * 1023 for _ in texts],
                model=self.model_name,
                dimensions=self.dimensions,
                latency_ms=1.0,
            )

    storage = LocalPrivateStorage(settings.local_storage_root)
    with session_factory() as db:
        doc = Document(
            id=uuid.uuid4(),
            org_id=world.org_a.id,
            department_id=world.dept_eng.id,
            owner_id=world.emp_eng_1.id,
            title="Gemini Travel Policy",
            original_filename="gemini-policy.txt",
            classification_level="department",
            status="active",
        )
        db.add(doc)
        db.flush()
        ver_id = uuid.uuid4()
        key = build_storage_key(world.org_a.id, doc.id, ver_id)
        payload = b"Domestic hotel cap is $245 per night."
        storage.put_bytes(key, payload)
        ver = DocumentVersion(
            id=ver_id,
            document_id=doc.id,
            org_id=world.org_a.id,
            version_number=1,
            original_filename="gemini-policy.txt",
            storage_key=key,
            storage_backend="local",
            detected_mime="text/plain",
            file_ext=".txt",
            size_bytes=len(payload),
            sha256_hash="b" * 64,
            malware_scan_status="clean",
            processing_status="queued",
            created_by=world.emp_eng_1.id,
        )
        db.add(ver)
        db.flush()
        doc.current_version_id = ver.id
        job = create_or_get_ingestion_job(db, doc=doc, version=ver, settings=settings)
        db.commit()

        emb_provider = _FakeGeminiEmb()
        result_job = run_ingestion_job(db, job_id=job.id, settings=settings, storage=storage, embedding_provider=emb_provider)
        assert result_job.status == "indexed"

        actor = AuthContext(
            user_id=world.emp_eng_1.id,
            org_id=world.org_a.id,
            department_id=world.dept_eng.id,
            role_id=world.emp_eng_1.role_id,
            role_name="employee",
            email=world.emp_eng_1.email,
            full_name=world.emp_eng_1.full_name,
            group_ids=[],
        )
        outcome = execute_authorized_search(
            db,
            actor=actor,
            query="hotel cap",
            mode="semantic",
            settings=settings,
            filters=RetrievalFilters(),
            embedding_provider=emb_provider,
        )
        assert outcome.semantic_candidate_count == 1
        assert len(outcome.chunks) == 1
        assert "245" in outcome.chunks[0].content


def test_vercel_entrypoint_imports_app_cleanly() -> None:
    root_dir = Path(__file__).resolve().parents[2]
    entry_path = root_dir / "api" / "index.py"
    spec = importlib.util.spec_from_file_location("vercel_api_index", entry_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert hasattr(module, "app")
