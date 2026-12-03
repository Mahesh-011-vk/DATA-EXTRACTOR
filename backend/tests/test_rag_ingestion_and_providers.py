from __future__ import annotations

import hashlib
import io
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

import fitz  # PyMuPDF
import httpx
import openpyxl
import pytest
from docx import Document as DocxDocument
from PIL import Image, ImageDraw
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.exceptions import ProviderNotConfiguredError, QuarantinedFileError, ValidationRejectedError
from app.models.document import Document, DocumentVersion
from app.models.ingestion import DocumentChunk, EmbeddingRecord
from app.services import ai_providers
from app.services.ai_providers import (
    EmbeddingBatchResult,
    EmbeddingProvider,
    NoOpRerankerProvider,
    OllamaChatProvider,
    OllamaEmbeddingProvider,
    RerankCandidate,
    check_ollama_health,
    get_reranker_provider,
)
from app.services.chunking import chunk_structured_segments
from app.services.extraction import extract_structured_segments
from app.services.indexing import create_or_get_ingestion_job, run_ingestion_job
from app.services.storage import LocalPrivateStorage
from tests.conftest import login_as


class _CountingDeterministicEmbeddingProvider(EmbeddingProvider):
    """Test-only deterministic 1024-d embedder that tracks call/text counts for cache assertions."""

    model_name = "bge-m3"
    model_version = "test-v1"
    dimensions = 1024

    def __init__(self) -> None:
        self.embed_calls: list[list[str]] = []

    def embed_texts(self, texts: list[str]) -> EmbeddingBatchResult:
        self.embed_calls.append(list(texts))
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dimensions
            for token in text.lower().split():
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dimensions
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return EmbeddingBatchResult(
            vectors=vectors,
            model=self.model_name,
            dimensions=self.dimensions,
            latency_ms=1.5,
        )


class _FailingEmbeddingProvider(EmbeddingProvider):
    model_name = "bge-m3"
    model_version = "failing-v2"
    dimensions = 1024

    def embed_texts(self, texts: list[str]) -> EmbeddingBatchResult:
        del texts
        raise ProviderNotConfiguredError("Simulated missing Ollama model.")


def _build_mixed_pdf_bytes() -> bytes:
    """Create a 2-page PDF: page 1 digital text + bordered table, page 2 pure raster image for OCR."""
    doc = fitz.open()
    page1 = doc.new_page(width=612, height=792)
    page1.insert_text((50, 60), "1. Security Control Policy", fontsize=14)
    page1.insert_text(
        (50, 90),
        "All confidential treasury records must remain inside private storage with MFA enabled.",
        fontsize=11,
    )
    # Draw bordered 3x3 table so PyMuPDF find_tables detects table structure cleanly
    x0, y0, col_w, row_h = 50, 140, 150, 26
    rows = [
        ["Control ID", "Owner", "Status"],
        ["CTRL-904", "Security", "Active"],
        ["CTRL-905", "Treasury", "Mandatory"],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            rect = fitz.Rect(x0 + c_idx * col_w, y0 + r_idx * row_h, x0 + (c_idx + 1) * col_w, y0 + (r_idx + 1) * row_h)
            page1.draw_rect(rect, color=(0, 0, 0), width=1.0)
            page1.insert_text((rect.x0 + 6, rect.y0 + 17), val, fontsize=10)

    # Page 2: Scanned-style image only (zero embedded PDF characters)
    img = Image.new("RGB", (1100, 320), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 80), "SCANNED VENDOR INVOICE INV-88412", fill="black")
    draw.text((40, 140), "APPROVED SETTLEMENT AMOUNT USD 42900", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    page2 = doc.new_page(width=612, height=792)
    page2.insert_image(fitz.Rect(40, 60, 560, 240), stream=buf.getvalue())
    out = doc.tobytes()
    doc.close()
    return out


def _build_docx_bytes_with_large_table() -> bytes:
    d = DocxDocument()
    d.add_heading("Annual Audit Specification", level=1)
    d.add_paragraph("Section A outlines internal retention rules for vendor ledgers and contracts.")
    tbl = d.add_table(rows=1, cols=3)
    hdr = tbl.rows[0].cells
    hdr[0].text = "Policy Code"
    hdr[1].text = "Department"
    hdr[2].text = "Retention Years"
    for idx in range(1, 36):
        row = tbl.add_row().cells
        row[0].text = f"RET-{1000 + idx}"
        row[1].text = "Finance & Legal Compliance Division"
        row[2].text = f"{(idx % 7) + 3} years mandatory archival"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _build_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "VendorLimits"
    ws1.append(["VendorCode", "ApprovalTier", "MaxUSD"])
    ws1.append(["VND-771", "Tier-1", "125000"])
    ws1.append(["VND-772", "Tier-2", "250000"])

    ws2 = wb.create_sheet("IncidentSLA")
    ws2.append(["Severity", "AckMinutes", "ResolveHours"])
    ws2.append(["SEV-1", "15", "4"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_rag_config_invariants_and_external_blocking() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, rag_chunk_size=500, rag_chunk_overlap=500)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, rag_top_k=5, rag_final_context_k=8)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, embedding_dimensions=768)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, allow_external_ai=False, ollama_base_url="https://api.openai.com")

    # Direct provider check refuses remote hosts if external AI is disabled
    s_local = Settings(_env_file=None, allow_external_ai=False, ollama_base_url="http://127.0.0.1:11434")
    assert OllamaEmbeddingProvider(s_local).dimensions == 1024


def test_structure_aware_extraction_and_chunking_all_formats() -> None:
    settings = Settings(_env_file=None, extraction_timeout_seconds=15)

    # 1. Mixed digital + scanned PDF
    pdf_res = extract_structured_segments(_build_mixed_pdf_bytes(), ".pdf", settings)
    assert pdf_res.page_count == 2
    assert "PyMuPDF + Tesseract OCR" in pdf_res.method
    pdf_chunks = chunk_structured_segments(
        pdf_res.segments,
        filename="security_and_scan.pdf",
        department_id="dept-sec",
        chunk_size=120,
        chunk_overlap=25,
    )
    assert pdf_chunks
    assert any(c.page_start == 1 for c in pdf_chunks)
    ocr_chunks = [c for c in pdf_chunks if c.element_type == "ocr_page"]
    assert ocr_chunks
    assert any("88412" in c.content or "42900" in c.content for c in ocr_chunks)
    assert all(c.page_start == 2 for c in ocr_chunks)

    # 2. DOCX heading + large table header preservation
    docx_res = extract_structured_segments(_build_docx_bytes_with_large_table(), ".docx", settings)
    docx_chunks = chunk_structured_segments(
        docx_res.segments,
        filename="audit_spec.docx",
        department_id="dept-fin",
        chunk_size=120,
        chunk_overlap=20,
    )
    table_chunks = [c for c in docx_chunks if c.element_type == "table"]
    assert len(table_chunks) >= 2
    for tchunk in table_chunks:
        assert "Policy Code" in tchunk.content
        assert tchunk.section_path is not None

    # 3. XLSX multi-sheet provenance
    xlsx_res = extract_structured_segments(_build_xlsx_bytes(), ".xlsx", settings)
    xlsx_chunks = chunk_structured_segments(
        xlsx_res.segments,
        filename="controls.xlsx",
        department_id="dept-fin",
        chunk_size=150,
        chunk_overlap=20,
    )
    sheets_seen = {c.sheet_name for c in xlsx_chunks}
    assert sheets_seen == {"VendorLimits", "IncidentSLA"}
    assert all(c.row_start is not None and c.row_end is not None for c in xlsx_chunks)

    # 4. CSV & TXT headings + overlap + content hashes
    csv_res = extract_structured_segments(b"id,note\n1,Alpha\n2,Beta\n", ".csv", settings)
    csv_chunks = chunk_structured_segments(csv_res.segments, filename="notes.csv", department_id=None)
    assert len(csv_chunks) == 1
    assert csv_chunks[0].element_type == "spreadsheet_rows"
    assert csv_chunks[0].content_hash

    txt_payload = (
        "1. Retention Scope\n\n"
        + ("Quarterly financial statements require dual signoff before archiving. " * 20)
        + "\n\n2. Exception Workflow\n\nExceptions require CISO approval."
    ).encode("utf-8")
    txt_res = extract_structured_segments(txt_payload, ".txt", settings)
    txt_chunks = chunk_structured_segments(
        txt_res.segments,
        filename="policy.txt",
        department_id=None,
        chunk_size=80,
        chunk_overlap=20,
    )
    assert len(txt_chunks) >= 2
    assert any(c.section_path == "2. Exception Workflow" for c in txt_chunks)


def test_ollama_providers_mock_transport_and_missing_models(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    attempt_counter = {"embed": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        calls.append((request.url.path, body))
        if request.url.path == "/api/embed":
            model = body.get("model")
            if model == "missing-embed":
                return httpx.Response(404, json={"error": "model not found"})
            if model == "bad-dim":
                return httpx.Response(200, json={"embeddings": [[0.1] * 512]})
            attempt_counter["embed"] += 1
            if attempt_counter["embed"] == 1:
                return httpx.Response(500, json={"error": "transient overload"})
            inputs = body["input"]
            return httpx.Response(200, json={"embeddings": [[0.01] * 1024 for _ in inputs]})
        if request.url.path == "/api/chat":
            if body.get("model") == "missing-chat":
                return httpx.Response(404, json={"error": "model not found"})
            return httpx.Response(
                200,
                json={
                    "model": body.get("model"),
                    "message": {"role": "assistant", "content": '{"answer":"ok","grounded":false,"confidence":"insufficient","citations":[]}'},
                    "prompt_eval_count": 42,
                    "eval_count": 18,
                },
            )
        return httpx.Response(404)

    settings = Settings(
        _env_file=None,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_embed_batch_size=2,
        ollama_max_retries=1,
        ollama_embedding_model="bge-m3",
        ollama_chat_model="qwen3.5:4b",
        rag_reranker_enabled=False,
    )
    monkeypatch.setattr(
        ai_providers,
        "_build_ollama_client",
        lambda s: httpx.Client(base_url=s.ollama_base_url, transport=httpx.MockTransport(_handler)),
    )

    emb_provider = OllamaEmbeddingProvider(settings)
    batch_res = emb_provider.embed_texts(["chunk one", "chunk two", "chunk three"])
    assert len(batch_res.vectors) == 3
    assert all(len(v) == 1024 for v in batch_res.vectors)
    # 3 inputs with batch_size=2 + 1 retry on first batch = 3 embed requests
    assert sum(1 for p, _ in calls if p == "/api/embed") == 3

    bad_dim_settings = settings.model_copy(update={"ollama_embedding_model": "bad-dim"})
    with pytest.raises(ValidationRejectedError):
        OllamaEmbeddingProvider(bad_dim_settings).embed_texts(["hello"])

    missing_emb_settings = settings.model_copy(update={"ollama_embedding_model": "missing-embed"})
    with pytest.raises(ProviderNotConfiguredError, match="ollama pull missing-embed"):
        OllamaEmbeddingProvider(missing_emb_settings).embed_texts(["hello"])

    chat_res = OllamaChatProvider(settings).generate_chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert chat_res.prompt_tokens == 42
    assert chat_res.completion_tokens == 18

    missing_chat_settings = settings.model_copy(update={"ollama_chat_model": "missing-chat"})
    with pytest.raises(ProviderNotConfiguredError, match="ollama pull missing-chat"):
        OllamaChatProvider(missing_chat_settings).generate_chat([{"role": "user", "content": "hi"}])

    reranker = get_reranker_provider(settings)
    assert isinstance(reranker, NoOpRerankerProvider)
    rerank_res = reranker.rerank("query", [RerankCandidate(chunk_id="c1", text="alpha", initial_score=0.5)], top_k=5)
    assert rerank_res.active is False
    assert "RAG_RERANKER_ENABLED=false" in (rerank_res.reason or "")

    # Disabled cross-encoder without local weights fails open safely
    enabled_reranker = get_reranker_provider(settings.model_copy(update={"rag_reranker_enabled": True, "rag_reranker_model": "nonexistent/local-reranker"}))
    rr = enabled_reranker.rerank("query", [RerankCandidate(chunk_id="c1", text="alpha", initial_score=0.4)], top_k=5)
    assert rr.active is False
    assert rr.scores_by_chunk_id["c1"] == pytest.approx(0.4)


def test_live_ollama_health_probe_if_running() -> None:
    """Verify local Ollama health check never downloads models and accurately reports missing models."""
    settings = Settings(
        _env_file=None,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_embedding_model="bge-m3",
        ollama_chat_model="qwen3.5:4b",
    )
    probe = check_ollama_health(settings)
    if probe.get("status") == "unavailable":
        pytest.skip("Local Ollama service not listening on 127.0.0.1:11434.")
    assert probe["status"] in {"ok", "missing_models"}
    assert "installed_models" in probe
    if not probe.get("embedding_model_installed"):
        with pytest.raises(ProviderNotConfiguredError, match="ollama pull bge-m3"):
            OllamaEmbeddingProvider(settings).embed_texts(["probe"])


def test_incremental_indexing_reindexing_failure_and_quarantine_gate(test_env) -> None:
    app, settings, session_factory, world = test_env
    storage: LocalPrivateStorage = app.state.storage_backend
    counting_embedder = _CountingDeterministicEmbeddingProvider()
    app.state.embedding_provider = counting_embedder

    client, csrf = login_as(app, world.doc_manager_eng.email)

    # Upload clean v1 document via API (queued immediately in test mode)
    v1_text = (
        "1. Access Governance\n\nAll treasury transfers require two hardware security keys.\n\n"
        "2. Backup Cadence\n\nImmutable snapshots run every four hours in primary vault."
    ).encode("utf-8")
    up1 = client.post(
        "/api/v1/documents",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("treasury_policy.txt", v1_text, "text/plain")},
        data={"title": "Treasury Policy", "classification_level": "department"},
    )
    assert up1.status_code == 201, up1.text
    doc_id = uuid.UUID(up1.json()["id"])
    v1_id = uuid.UUID(up1.json()["current_version"]["id"])
    job1_id = uuid.UUID(up1.json()["latest_ingestion_job"]["id"])

    with session_factory() as db:
        job1 = run_ingestion_job(db, job_id=job1_id, settings=settings, storage=storage, embedding_provider=counting_embedder)
        assert job1.status == "indexed"
        assert job1.progress_pct == 100
        v1 = db.get(DocumentVersion, v1_id)
        assert v1 is not None and v1.processing_status == "indexed"
        first_call_count = len(counting_embedder.embed_calls)
        assert first_call_count >= 1
        chunk_count_v1 = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_version_id == v1_id))
        assert chunk_count_v1 and chunk_count_v1 >= 2

    # Upload v2 sharing paragraph 2 verbatim -> incremental cache reuses that chunk's embedding
    v2_text = (
        "1. Access Governance\n\nAll treasury transfers require three hardware security keys.\n\n"
        "2. Backup Cadence\n\nImmutable snapshots run every four hours in primary vault."
    ).encode("utf-8")
    up2 = client.post(
        f"/api/v1/documents/{doc_id}/versions",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("treasury_policy_v2.txt", v2_text, "text/plain")},
    )
    assert up2.status_code == 201, up2.text
    v2_id = uuid.UUID(up2.json()["current_version"]["id"])
    job2_id = uuid.UUID(up2.json()["latest_ingestion_job"]["id"])

    with session_factory() as db:
        pre_texts = sum(len(b) for b in counting_embedder.embed_calls)
        job2 = run_ingestion_job(db, job_id=job2_id, settings=settings, storage=storage, embedding_provider=counting_embedder)
        assert job2.status == "indexed"
        post_texts = sum(len(b) for b in counting_embedder.embed_calls)
        # Only changed chunk(s) embedded; cached chunk reused cleanly
        assert (post_texts - pre_texts) == 1

    # Re-index via API when provider fails -> prior indexed status & chunks on v2 stay intact!
    app.state.embedding_provider = _FailingEmbeddingProvider()
    re_res = client.post(f"/api/v1/documents/{doc_id}/reindex", headers={"X-CSRF-Token": csrf})
    assert re_res.status_code == 202, re_res.text
    fail_job_id = uuid.UUID(re_res.json()["id"])

    with session_factory() as db:
        failed_job = run_ingestion_job(db, job_id=fail_job_id, settings=settings, storage=storage, embedding_provider=_FailingEmbeddingProvider())
        assert failed_job.status == "failed"
        assert failed_job.error_category == "provider_not_configured"
        v2_refreshed = db.get(DocumentVersion, v2_id)
        assert v2_refreshed is not None
        assert v2_refreshed.processing_status == "indexed"
        v2_chunks_remaining = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_version_id == v2_id))
        assert v2_chunks_remaining and v2_chunks_remaining >= 2

    # Successful force reindex replaces chunks atomically without duplicate rows
    app.state.embedding_provider = counting_embedder
    re_ok = client.post(f"/api/v1/documents/{doc_id}/reindex", headers={"X-CSRF-Token": csrf})
    assert re_ok.status_code == 202
    ok_job_id = uuid.UUID(re_ok.json()["id"])
    with session_factory() as db:
        done_job = run_ingestion_job(db, job_id=ok_job_id, settings=settings, storage=storage, embedding_provider=counting_embedder)
        assert done_job.status == "indexed"
        idxs = list(
            db.scalars(
                select(DocumentChunk.chunk_index)
                .where(DocumentChunk.document_version_id == v2_id)
                .order_by(DocumentChunk.chunk_index.asc())
            ).all()
        )
        assert idxs == list(range(len(idxs)))

    # Initial indexing failure marks unindexed version failed
    up_init = client.post(
        "/api/v1/documents",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("init_fail.txt", b"Simple initial body text.", "text/plain")},
        data={"title": "Broken Init Doc", "classification_level": "department"},
    )
    assert up_init.status_code == 201, up_init.text
    q_doc_id = uuid.UUID(up_init.json()["id"])
    v_init_id = uuid.UUID(up_init.json()["current_version"]["id"])
    init_job_id = uuid.UUID(up_init.json()["latest_ingestion_job"]["id"])

    with session_factory() as db:
        res_fail = run_ingestion_job(db, job_id=init_job_id, settings=settings, storage=storage, embedding_provider=_FailingEmbeddingProvider())
        assert res_fail.status == "failed"
        v_check = db.get(DocumentVersion, v_init_id)
        assert v_check is not None and v_check.processing_status == "failed"

        # Quarantined version cannot be queued or indexed (both service-level and API 423)
        q_doc = db.get(Document, q_doc_id)
        assert q_doc is not None
        v_check.malware_scan_status = "infected"
        q_doc.status = "quarantined"
        db.commit()
        with pytest.raises(QuarantinedFileError):
            create_or_get_ingestion_job(db, doc=q_doc, version=v_check, settings=settings, force_reindex=True)

    re_q = client.post(f"/api/v1/documents/{q_doc_id}/reindex", headers={"X-CSRF-Token": csrf})
    assert re_q.status_code == 423
