from __future__ import annotations

import json
import math
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document, DocumentVersion
from app.models.ingestion import DocumentChunk, EmbeddingRecord
from app.models.conversation import SearchHistory
from app.repositories.document_repo import AuthContext, DocumentRepository
from app.services.ai_providers import (
    EmbeddingProvider,
    RerankCandidate,
    RerankerProvider,
    get_embedding_provider,
    get_reranker_provider,
)

SearchMode = Literal["hybrid", "semantic", "keyword"]

_IDENTIFIER_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[-_./$][A-Za-z0-9]+)+|\b[A-Z]{2,}-\d+\b")
_WORD_RE = re.compile(r"[A-Za-z0-9]{3,}")


@dataclass(frozen=True, slots=True)
class RetrievalFilters:
    document_ids: tuple[uuid.UUID, ...] = ()
    department_id: uuid.UUID | None = None
    category: str | None = None
    classification_level: str | None = None
    element_type: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    document_title: str
    filename: str
    version_number: int
    classification_level: str
    category: str | None
    department_id: uuid.UUID | None
    chunk_index: int
    content: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    sheet_name: str | None
    row_start: int | None
    row_end: int | None
    element_type: str
    vector_score: float | None = None
    keyword_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None


@dataclass(frozen=True, slots=True)
class RetrievalOutcome:
    chunks: list[RetrievedChunk]
    mode: SearchMode
    embedding_latency_ms: float
    retrieval_latency_ms: float
    rerank_latency_ms: float
    reranker_active: bool
    reranker_provider: str
    reranker_reason: str | None
    semantic_candidate_count: int
    keyword_candidate_count: int
    metadata: dict[str, object] = field(default_factory=dict)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _build_authorized_chunk_predicates(
    actor: AuthContext,
    filters: RetrievalFilters,
) -> list[object]:
    """
    Mandatory retrieval-time authorization + active/clean/indexed version predicates.
    Applied inside SQL before candidate retrieval or ranking.
    """
    acl_clause = DocumentRepository.build_read_acl_clause(actor)
    preds: list[object] = [
        acl_clause,
        Document.status == "active",
        Document.deleted_at.is_(None),
        DocumentVersion.id == Document.current_version_id,
        DocumentVersion.malware_scan_status == "clean",
        DocumentVersion.processing_status == "indexed",
        DocumentChunk.org_id == actor.org_id,
    ]
    if filters.document_ids:
        preds.append(Document.id.in_(filters.document_ids))
    if filters.department_id is not None:
        preds.append(Document.department_id == filters.department_id)
    if filters.category:
        preds.append(Document.category == filters.category.strip())
    if filters.classification_level:
        preds.append(Document.classification_level == filters.classification_level.strip())
    if filters.element_type:
        preds.append(DocumentChunk.element_type == filters.element_type.strip())
    return preds


def _row_to_chunk(
    row: object,
    *,
    vector_score: float | None = None,
    keyword_score: float | None = None,
    rrf_score: float = 0.0,
    rerank_score: float | None = None,
) -> RetrievedChunk:
    chunk, doc, ver = row[0], row[1], row[2]  # type: ignore[index]
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=doc.id,
        document_version_id=ver.id,
        document_title=doc.title,
        filename=ver.original_filename,
        version_number=ver.version_number,
        classification_level=doc.classification_level,
        category=doc.category,
        department_id=doc.department_id,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        section_path=chunk.section_path,
        sheet_name=chunk.sheet_name,
        row_start=chunk.row_start,
        row_end=chunk.row_end,
        element_type=chunk.element_type,
        vector_score=vector_score,
        keyword_score=keyword_score,
        rrf_score=rrf_score,
        rerank_score=rerank_score,
    )


def semantic_retrieve(
    db: Session,
    *,
    actor: AuthContext,
    query_embedding: list[float],
    settings: Settings,
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievedChunk]:
    """Authorized pgvector cosine retrieval (with SQL-scoped fallback for SQLite unit tests)."""
    if len(query_embedding) != settings.embedding_dimensions:
        raise ValueError(
            f"Query embedding dimension mismatch: expected {settings.embedding_dimensions}, got {len(query_embedding)}."
        )
    dialect_name = db.bind.dialect.name if db.bind is not None else "postgresql"
    preds = _build_authorized_chunk_predicates(actor, filters)
    preds.extend(
        [
            EmbeddingRecord.embedding_model == settings.ollama_embedding_model,
            EmbeddingRecord.dimensions == settings.embedding_dimensions,
        ]
    )

    if dialect_name == "postgresql":
        dist_expr = EmbeddingRecord.embedding.cosine_distance(query_embedding)
        stmt = (
            select(DocumentChunk, Document, DocumentVersion, dist_expr.label("cosine_dist"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
            .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
            .where(*preds)
            .order_by(dist_expr.asc())
            .limit(limit)
        )
        rows = db.execute(stmt).all()
        hits = [
            _row_to_chunk(row, vector_score=round(max(0.0, 1.0 - float(row[3])), 6))
            for row in rows
        ]
        return _filter_semantic_floor(hits, min_similarity=settings.rag_min_semantic_similarity, limit=limit)

    # SQLite fallback strictly runs the exact SQL ACL query first, never loading unauthorized rows.
    stmt = (
        select(DocumentChunk, Document, DocumentVersion, EmbeddingRecord.embedding)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
        .where(*preds)
    )
    scored: list[tuple[float, RetrievedChunk]] = []
    for row in db.execute(stmt).all():
        raw_vec = row[3]
        vec = json.loads(raw_vec) if isinstance(raw_vec, str) else list(raw_vec)
        if len(vec) != settings.embedding_dimensions:
            continue
        sim = _cosine_similarity(query_embedding, [float(v) for v in vec])
        if sim >= settings.rag_min_semantic_similarity:
            scored.append((sim, _row_to_chunk(row, vector_score=round(sim, 6))))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:limit]]


def _filter_semantic_floor(
    hits: list[RetrievedChunk],
    *,
    min_similarity: float,
    limit: int,
) -> list[RetrievedChunk]:
    filtered = [h for h in hits if (h.vector_score or 0.0) >= min_similarity]
    return filtered[:limit]


def _extract_identifier_tokens(query: str) -> list[str]:
    tokens = _IDENTIFIER_TOKEN_RE.findall(query)
    # Include capitalized acronyms/codes or quoted phrases without SQL wildcards
    clean: list[str] = []
    for tok in tokens:
        safe_tok = tok.replace("%", "").replace("_", "").strip()
        if len(safe_tok) >= 3 and safe_tok not in clean:
            clean.append(safe_tok)
    return clean[:5]


def keyword_retrieve(
    db: Session,
    *,
    actor: AuthContext,
    query: str,
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievedChunk]:
    """Authorized PostgreSQL GIN Full-Text Search + parameterized exact identifier matching."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    dialect_name = db.bind.dialect.name if db.bind is not None else "postgresql"
    preds = _build_authorized_chunk_predicates(actor, filters)
    id_tokens = _extract_identifier_tokens(cleaned_query)

    if dialect_name == "postgresql":
        tsq = func.websearch_to_tsquery("english", cleaned_query)
        fts_match = DocumentChunk.content_tsv.op("@@")(tsq)
        rank_expr = func.coalesce(func.ts_rank_cd(DocumentChunk.content_tsv, tsq), 0.0)
        if id_tokens:
            id_clauses = [DocumentChunk.content.ilike(f"%{tok}%") for tok in id_tokens]
            match_expr = or_(fts_match, *id_clauses)
        else:
            match_expr = fts_match

        stmt = (
            select(DocumentChunk, Document, DocumentVersion, rank_expr.label("kw_rank"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
            .where(*preds, match_expr)
            .order_by(rank_expr.desc(), DocumentChunk.chunk_index.asc())
            .limit(limit)
        )
        rows = db.execute(stmt).all()
        if not rows and _WORD_RE.findall(cleaned_query):
            # Parameterized OR fallback requiring multi-term coverage for longer queries to avoid single-word noise
            words = sorted(set(_WORD_RE.findall(cleaned_query.lower())))[:8]
            min_word_hits = 2 if len(words) >= 3 else 1
            word_clauses = [DocumentChunk.content.ilike(f"%{w}%") for w in words]
            fb_stmt = (
                select(DocumentChunk, Document, DocumentVersion)
                .join(Document, Document.id == DocumentChunk.document_id)
                .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
                .where(*preds, or_(*word_clauses))
                .limit(limit * 2)
            )
            fb_rows = db.execute(fb_stmt).all()
            scored_fb: list[tuple[float, RetrievedChunk]] = []
            for row in fb_rows:
                lowered = row[0].content.lower()
                hits = sum(1 for w in words if w in lowered)
                id_match = any(tok.lower() in lowered for tok in id_tokens)
                if hits < min_word_hits and not id_match:
                    continue
                score = hits / max(len(words), 1)
                scored_fb.append((score, _row_to_chunk(row, keyword_score=round(score, 6))))
            scored_fb.sort(key=lambda item: item[0], reverse=True)
            return [item[1] for item in scored_fb[:limit]]

        results: list[RetrievedChunk] = []
        for row in rows:
            kw_score = float(row[3] or 0.0)
            lowered = row[0].content.lower()
            id_boost = sum(0.25 for tok in id_tokens if tok.lower() in lowered)
            results.append(_row_to_chunk(row, keyword_score=round(kw_score + id_boost, 6)))
        results.sort(key=lambda c: c.keyword_score or 0.0, reverse=True)
        return results[:limit]

    # SQLite fallback strictly enforces SQL ACL first, scoring lexical term/identifier coverage.
    terms = sorted(set(_WORD_RE.findall(cleaned_query.lower())))[:12]
    all_needles = terms + [tok.lower() for tok in id_tokens]
    if not all_needles:
        return []
    like_clauses = [DocumentChunk.content.ilike(f"%{needle}%") for needle in all_needles]
    stmt = (
        select(DocumentChunk, Document, DocumentVersion)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .where(*preds, or_(*like_clauses))
    )
    scored: list[tuple[float, RetrievedChunk]] = []
    min_term_hits = 2 if len(terms) >= 3 else 1
    for row in db.execute(stmt).all():
        lowered = row[0].content.lower()
        term_hits = sum(1 for w in terms if w in lowered)
        id_hits = sum(2 for tok in id_tokens if tok.lower() in lowered)
        if term_hits < min_term_hits and id_hits == 0:
            continue
        score = (term_hits + id_hits) / max(len(terms) + len(id_tokens), 1)
        if score > 0:
            scored.append((score, _row_to_chunk(row, keyword_score=round(score, 6))))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:limit]]


def reciprocal_rank_fusion(
    semantic_hits: list[RetrievedChunk],
    keyword_hits: list[RetrievedChunk],
    *,
    rrf_k: int = 60,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
) -> list[RetrievedChunk]:
    """Merge semantic and keyword rankings cleanly using Reciprocal Rank Fusion."""
    merged: dict[uuid.UUID, dict[str, object]] = {}

    for rank, hit in enumerate(semantic_hits, start=1):
        entry = merged.setdefault(
            hit.chunk_id,
            {"chunk": hit, "sem_score": hit.vector_score, "kw_score": None, "rrf": 0.0},
        )
        entry["sem_score"] = hit.vector_score
        entry["rrf"] = float(entry["rrf"]) + (semantic_weight / (rrf_k + rank))

    for rank, hit in enumerate(keyword_hits, start=1):
        entry = merged.setdefault(
            hit.chunk_id,
            {"chunk": hit, "sem_score": None, "kw_score": hit.keyword_score, "rrf": 0.0},
        )
        entry["kw_score"] = hit.keyword_score
        entry["rrf"] = float(entry["rrf"]) + (keyword_weight / (rrf_k + rank))

    fused: list[RetrievedChunk] = []
    for data in merged.values():
        base: RetrievedChunk = data["chunk"]  # type: ignore[assignment]
        fused.append(
            RetrievedChunk(
                chunk_id=base.chunk_id,
                document_id=base.document_id,
                document_version_id=base.document_version_id,
                document_title=base.document_title,
                filename=base.filename,
                version_number=base.version_number,
                classification_level=base.classification_level,
                category=base.category,
                department_id=base.department_id,
                chunk_index=base.chunk_index,
                content=base.content,
                page_start=base.page_start,
                page_end=base.page_end,
                section_path=base.section_path,
                sheet_name=base.sheet_name,
                row_start=base.row_start,
                row_end=base.row_end,
                element_type=base.element_type,
                vector_score=data["sem_score"],  # type: ignore[arg-type]
                keyword_score=data["kw_score"],  # type: ignore[arg-type]
                rrf_score=round(float(data["rrf"]), 6),
                rerank_score=None,
            )
        )
    fused.sort(key=lambda item: item.rrf_score, reverse=True)
    return fused


def execute_authorized_search(
    db: Session,
    *,
    actor: AuthContext,
    query: str,
    settings: Settings,
    mode: SearchMode = "hybrid",
    filters: RetrievalFilters | None = None,
    top_k: int | None = None,
    record_history: bool = True,
    embedding_provider: EmbeddingProvider | None = None,
    reranker_provider: RerankerProvider | None = None,
) -> RetrievalOutcome:
    """Run ACL-enforced semantic, keyword, or RRF hybrid retrieval with optional reranking."""
    active_filters = filters or RetrievalFilters()
    limit = top_k or settings.rag_final_context_k
    candidate_k = max(settings.rag_top_k, settings.rag_rerank_candidate_k, limit)

    emb_ms = 0.0
    semantic_hits: list[RetrievedChunk] = []
    keyword_hits: list[RetrievedChunk] = []

    t_ret_start = time.perf_counter()
    if mode in {"hybrid", "semantic"}:
        provider = embedding_provider or get_embedding_provider(settings)
        emb_res = provider.embed_texts([query])
        emb_ms = emb_res.latency_ms
        semantic_hits = semantic_retrieve(
            db,
            actor=actor,
            query_embedding=emb_res.vectors[0],
            settings=settings,
            filters=active_filters,
            limit=candidate_k,
        )

    if mode in {"hybrid", "keyword"}:
        keyword_hits = keyword_retrieve(
            db,
            actor=actor,
            query=query,
            filters=active_filters,
            limit=candidate_k,
        )

    if mode == "semantic":
        fused = [
            replace(c, rrf_score=round(float(c.vector_score or 0.0), 6))
            for c in semantic_hits
        ]
    elif mode == "keyword":
        fused = [
            replace(c, rrf_score=round(float(c.keyword_score or 0.0), 6))
            for c in keyword_hits
        ]
    else:
        fused = reciprocal_rank_fusion(semantic_hits, keyword_hits)

    reranker = reranker_provider or get_reranker_provider(settings)
    rerank_inputs = [
        RerankCandidate(chunk_id=str(c.chunk_id), text=c.content, initial_score=c.rrf_score)
        for c in fused[: settings.rag_rerank_candidate_k]
    ]
    rerank_res = reranker.rerank(query, rerank_inputs, top_k=limit)

    final_candidates: list[RetrievedChunk] = []
    for chunk in fused[: settings.rag_rerank_candidate_k]:
        cid = str(chunk.chunk_id)
        r_score = rerank_res.scores_by_chunk_id.get(cid) if rerank_res.active else None
        final_candidates.append(
            replace(chunk, rerank_score=round(r_score, 6) if r_score is not None else None)
        )
    if rerank_res.active:
        final_candidates.sort(
            key=lambda c: (c.rerank_score if c.rerank_score is not None else -1e9, c.rrf_score),
            reverse=True,
        )
    elif mode in {"hybrid", "semantic"} and final_candidates:
        best_vec = max((c.vector_score for c in final_candidates if c.vector_score is not None), default=0.0)
        vec_floor = max(settings.rag_min_semantic_similarity, best_vec - settings.rag_score_margin_drop)
        final_candidates = [
            c
            for c in final_candidates
            if (c.keyword_score is not None and c.keyword_score > 0)
            or (c.vector_score is not None and c.vector_score >= vec_floor)
        ]
    selected = final_candidates[:limit]
    total_ms = round((time.perf_counter() - t_ret_start) * 1000.0, 2)

    if record_history:
        db.add(
            SearchHistory(
                org_id=actor.org_id,
                user_id=actor.user_id,
                query_text=query.strip()[:1000],
                search_mode=mode,
                filters_json={
                    "category": active_filters.category,
                    "classification_level": active_filters.classification_level,
                    "department_id": str(active_filters.department_id) if active_filters.department_id else None,
                    "document_ids": [str(d) for d in active_filters.document_ids],
                },
                result_count=len(selected),
                latency_ms=int(round(total_ms)),
            )
        )
        db.commit()

    return RetrievalOutcome(
        chunks=selected,
        mode=mode,
        embedding_latency_ms=round(emb_ms, 2),
        retrieval_latency_ms=total_ms,
        rerank_latency_ms=round(rerank_res.latency_ms, 2),
        reranker_active=rerank_res.active,
        reranker_provider=rerank_res.provider,
        reranker_reason=rerank_res.reason,
        semantic_candidate_count=len(semantic_hits),
        keyword_candidate_count=len(keyword_hits),
        metadata={
            "candidate_pool_size": len(fused),
            "returned_count": len(selected),
        },
    )
