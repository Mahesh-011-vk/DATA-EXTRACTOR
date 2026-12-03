from __future__ import annotations

import json
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    ProviderNotConfiguredError,
    QuarantinedFileError,
    ValidationRejectedError,
)
from app.core.logging import get_logger
from app.core.security import utc_now
from app.models.document import Document, DocumentVersion
from app.models.ingestion import DocumentChunk, EmbeddingRecord, IngestionJob
from app.services.ai_providers import EmbeddingProvider, get_embedding_provider
from app.services.audit_service import record_audit_event
from app.services.chunking import DocumentChunkDraft, chunk_structured_segments
from app.services.extraction import extract_structured_segments
from app.services.storage import StorageBackend

logger = get_logger(__name__)


def _serialize_vector_for_dialect(vec: list[float], dialect_name: str) -> object:
    if dialect_name == "postgresql":
        return vec
    return json.dumps(vec)


def create_or_get_ingestion_job(
    db: Session,
    *,
    doc: Document,
    version: DocumentVersion,
    settings: Settings,
    force_reindex: bool = False,
) -> IngestionJob:
    """Create or return an idempotent IngestionJob for a clean, active document version."""
    if doc.status == "quarantined" or version.malware_scan_status != "clean":
        raise QuarantinedFileError("Quarantined or unverified documents cannot be indexed.")

    model_name = settings.ollama_embedding_model
    idempotency_key = (
        f"reindex:{version.id}:{model_name}:{uuid.uuid4().hex[:8]}"
        if force_reindex
        else f"ingest:{version.id}:{model_name}:v1"
    )
    existing = db.scalars(
        select(IngestionJob).where(IngestionJob.idempotency_key == idempotency_key)
    ).first()
    if existing is not None:
        return existing

    job = IngestionJob(
        org_id=doc.org_id,
        document_version_id=version.id,
        idempotency_key=idempotency_key,
        status="queued",
        current_stage="queued",
        progress_pct=0,
    )
    db.add(job)
    db.flush()
    return job


def _lookup_cached_embeddings(
    db: Session,
    *,
    org_id: uuid.UUID,
    content_hashes: list[str],
    embedding_model: str,
    embedding_version: str,
    dimensions: int,
    dialect_name: str,
) -> dict[str, list[float]]:
    if not content_hashes:
        return {}
    stmt = (
        select(DocumentChunk.content_hash, EmbeddingRecord.embedding)
        .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
        .where(
            DocumentChunk.org_id == org_id,
            DocumentChunk.content_hash.in_(content_hashes),
            EmbeddingRecord.embedding_model == embedding_model,
            EmbeddingRecord.embedding_version == embedding_version,
            EmbeddingRecord.dimensions == dimensions,
        )
    )
    cached: dict[str, list[float]] = {}
    for chash, raw_vec in db.execute(stmt).all():
        if not chash or chash in cached:
            continue
        if dialect_name == "postgresql":
            vec = [float(x) for x in raw_vec]
        else:
            vec = [float(x) for x in json.loads(raw_vec)] if isinstance(raw_vec, str) else [float(x) for x in raw_vec]
        if len(vec) == dimensions:
            cached[chash] = vec
    return cached


def run_ingestion_job(
    db: Session,
    *,
    job_id: uuid.UUID,
    settings: Settings,
    storage: StorageBackend,
    embedding_provider: EmbeddingProvider | None = None,
) -> IngestionJob:
    """
    Execute the complete extraction -> structure-aware chunking -> embedding -> vector/FTS
    indexing pipeline for an authorized, malware-clean DocumentVersion.
    """
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise AppError("ingestion_job_not_found", "Ingestion job not found.", status_code=404)

    version = db.get(DocumentVersion, job.document_version_id)
    if version is None:
        job.status = "failed"
        job.current_stage = "failed"
        job.error_category = "missing_version"
        job.error_detail = "Document version no longer exists."
        job.finished_at = utc_now()
        db.commit()
        return job

    doc = db.get(Document, version.document_id)
    if doc is None or doc.deleted_at is not None or doc.status == "quarantined" or version.malware_scan_status != "clean":
        job.status = "quarantined"
        job.current_stage = "blocked_quarantine"
        job.error_category = "malware_gate_blocked"
        job.error_detail = "Quarantined or deleted versions cannot be indexed."
        job.finished_at = utc_now()
        db.commit()
        return job

    dialect_name = db.bind.dialect.name if db.bind is not None else "postgresql"
    was_previously_indexed = version.processing_status == "indexed"
    provider = embedding_provider or get_embedding_provider(settings)
    if provider.dimensions != settings.embedding_dimensions or settings.embedding_dimensions != 1024:
        job.status = "failed"
        job.current_stage = "failed"
        job.error_category = "embedding_dimension_mismatch"
        job.error_detail = (
            f"Expected 1024-dimensional embeddings for pgvector schema, got {provider.dimensions}."
        )
        job.finished_at = utc_now()
        db.commit()
        raise ValidationRejectedError(job.error_detail, code="embedding_dimension_mismatch", status_code=422)

    job.started_at = job.started_at or utc_now()
    job.attempt_count += 1
    job.status = "running"
    job.current_stage = "extracting"
    job.progress_pct = 20
    job.error_category = None
    job.error_detail = None
    if not was_previously_indexed:
        version.processing_status = "extracting"
    db.commit()

    try:
        raw_bytes = storage.get_bytes(version.storage_key)
        extracted = extract_structured_segments(raw_bytes, version.file_ext, settings)
        if not extracted.text.strip():
            raise ValidationRejectedError("No readable text extracted from version.", code="empty_text", status_code=422)

        version.extracted_text = extracted.text
        version.text_char_count = len(extracted.text)
        version.extraction_method = extracted.method
        if extracted.page_count is not None and version.page_count is None:
            version.page_count = extracted.page_count

        # Stage 2: Structure-aware chunking
        job.current_stage = "chunking"
        job.progress_pct = 45
        if not was_previously_indexed:
            version.processing_status = "chunking"
        db.commit()

        drafts: list[DocumentChunkDraft] = chunk_structured_segments(
            extracted.segments,
            filename=version.original_filename,
            department_id=str(doc.department_id) if doc.department_id else None,
            chunk_size=settings.rag_chunk_size,
            chunk_overlap=settings.rag_chunk_overlap,
        )
        if not drafts:
            raise ValidationRejectedError("Chunking produced zero non-empty chunks.", code="empty_chunks", status_code=422)

        # Stage 3: Incremental cache lookup + BGE-M3 embedding generation BEFORE swapping stored chunks
        job.current_stage = "embedding"
        job.progress_pct = 70
        if not was_previously_indexed:
            version.processing_status = "embedding"
        db.commit()

        unique_hashes = sorted({d.content_hash for d in drafts})
        cached_vectors = _lookup_cached_embeddings(
            db,
            org_id=doc.org_id,
            content_hashes=unique_hashes,
            embedding_model=provider.model_name,
            embedding_version=provider.model_version,
            dimensions=provider.dimensions,
            dialect_name=dialect_name,
        )

        missing_drafts = [d for d in drafts if d.content_hash not in cached_vectors]
        if missing_drafts:
            # Deduplicate identical chunk texts inside the same batch before calling Ollama
            texts_to_embed: list[str] = []
            seen_missing: dict[str, str] = {}
            for d in missing_drafts:
                if d.content_hash not in seen_missing:
                    seen_missing[d.content_hash] = d.content
                    texts_to_embed.append(d.content)
            embed_hashes = list(seen_missing.keys())
            batch_res = provider.embed_texts(texts_to_embed)
            for h, vec in zip(embed_hashes, batch_res.vectors, strict=True):
                if len(vec) != 1024:
                    raise ValidationRejectedError(
                        f"Embedding vector length {len(vec)} does not match VECTOR(1024).",
                        code="embedding_dimension_mismatch",
                        status_code=422,
                    )
                cached_vectors[h] = vec

        # Stage 4: Atomic DB swap for version chunks + vectors + PostgreSQL tsvector indexing
        job.current_stage = "indexing"
        job.progress_pct = 90
        if not was_previously_indexed:
            version.processing_status = "indexing"

        # Replace chunks for THIS version only; previous versions remain intact unless deleted.
        db.execute(delete(EmbeddingRecord).where(EmbeddingRecord.document_version_id == version.id))
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_version_id == version.id))
        db.flush()

        for draft in drafts:
            chunk = DocumentChunk(
                org_id=doc.org_id,
                department_id=doc.department_id,
                document_id=doc.id,
                document_version_id=version.id,
                chunk_index=draft.chunk_index,
                content=draft.content,
                content_hash=draft.content_hash,
                content_tsv=(
                    func.to_tsvector("english", draft.content)  # type: ignore[arg-type]
                    if dialect_name == "postgresql"
                    else draft.content.lower()
                ),
                token_count=draft.token_count,
                page_start=draft.page_start,
                page_end=draft.page_end,
                section_path=draft.section_path,
                sheet_name=draft.sheet_name,
                row_start=draft.row_start,
                row_end=draft.row_end,
                element_type=draft.element_type,
                char_start=draft.char_start,
                char_end=draft.char_end,
                metadata_json=draft.metadata_json,
            )
            db.add(chunk)
            db.flush()

            vector_vals = cached_vectors[draft.content_hash]
            emb = EmbeddingRecord(
                chunk_id=chunk.id,
                org_id=doc.org_id,
                document_id=doc.id,
                document_version_id=version.id,
                embedding_model=provider.model_name,
                embedding_version=provider.model_version,
                dimensions=provider.dimensions,
                embedding=_serialize_vector_for_dialect(vector_vals, dialect_name),
            )
            db.add(emb)

        version.processing_status = "indexed"
        doc.updated_at = utc_now()
        job.status = "indexed"
        job.current_stage = "indexed"
        job.progress_pct = 100
        job.finished_at = utc_now()
        db.commit()

        record_audit_event(
            db,
            event_type="document.indexed",
            resource_type="document_version",
            resource_id=str(version.id),
            org_id=doc.org_id,
            actor_user_id=version.created_by,
            outcome="success",
            details={
                "chunk_count": len(drafts),
                "embedding_model": provider.model_name,
                "dimensions": provider.dimensions,
                "cache_reused": len(drafts) - len(missing_drafts),
            },
        )
        return job

    except (ProviderNotConfiguredError, ValidationRejectedError, AppError) as exc:
        return _record_ingestion_failure(
            db,
            job_id=job_id,
            version_id=job.document_version_id,
            was_previously_indexed=was_previously_indexed,
            error_category=exc.code if hasattr(exc, "code") else exc.__class__.__name__,
            error_detail=str(exc)[:950],
            version_error_code=exc.__class__.__name__,
        )
    except Exception as exc:
        _record_ingestion_failure(
            db,
            job_id=job_id,
            version_id=job.document_version_id,
            was_previously_indexed=was_previously_indexed,
            error_category=exc.__class__.__name__,
            error_detail="Unexpected ingestion pipeline failure.",
            version_error_code=exc.__class__.__name__,
            version_error_message="Document indexing failed.",
        )
        logger.error("ingestion_unexpected_failure", job_id=str(job_id), exc_type=exc.__class__.__name__)
        raise


def _record_ingestion_failure(
    db: Session,
    *,
    job_id: uuid.UUID,
    version_id: uuid.UUID,
    was_previously_indexed: bool,
    error_category: str,
    error_detail: str,
    version_error_code: str,
    version_error_message: str | None = None,
) -> IngestionJob:
    db.rollback()
    failed_job = db.get(IngestionJob, job_id)
    failed_ver = db.get(DocumentVersion, version_id)
    if failed_job is not None:
        failed_job.status = "failed"
        failed_job.current_stage = "failed"
        failed_job.error_category = error_category
        failed_job.error_detail = error_detail
        failed_job.finished_at = utc_now()
    if failed_ver is not None and not was_previously_indexed:
        failed_ver.processing_status = "failed"
        failed_ver.error_code = version_error_code
        failed_ver.error_message = (version_error_message or error_detail)[:950]
    db.commit()
    logger.warning("ingestion_failed", job_id=str(job_id), error_category=error_category)
    assert failed_job is not None
    return failed_job
