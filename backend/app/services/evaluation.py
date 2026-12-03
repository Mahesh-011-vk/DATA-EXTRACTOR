from __future__ import annotations

import math
import resource
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.repositories.document_repo import AuthContext
from app.services.ai_providers import EmbeddingProvider, LLMProvider, RerankerProvider
from app.services.rag_service import answer_question_with_rag
from app.services.retrieval import RetrievalFilters, SearchMode, execute_authorized_search


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    case_id: str
    category: str
    query: str
    actor: AuthContext
    expected_doc_ids: tuple[uuid.UUID, ...]
    forbidden_doc_ids: tuple[uuid.UUID, ...] = ()
    expected_page: int | None = None
    expect_answerable: bool = True
    expect_conflict: bool = False
    mode_overrides: tuple[SearchMode, ...] = ("semantic", "keyword", "hybrid")


@dataclass(frozen=True, slots=True)
class CaseResult:
    case_id: str
    category: str
    mode: SearchMode
    retrieved_doc_ids: tuple[uuid.UUID, ...]
    retrieved_pages: tuple[int | None, ...]
    recall_at_k: float
    precision_at_k: float
    reciprocal_rank: float
    ndcg_at_k: float
    document_discovered: bool
    page_discovered: bool | None
    unauthorized_leak_count: int
    embedding_latency_ms: float
    retrieval_latency_ms: float
    rerank_latency_ms: float
    reranker_active: bool
    grounded: bool | None = None
    citations_valid: bool | None = None
    refusal_correct: bool | None = None
    generation_latency_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ModeBenchmarkSummary:
    mode: SearchMode
    query_count: int
    answerable_count: int
    mean_recall_at_k: float
    mean_precision_at_k: float
    mrr: float
    mean_ndcg_at_k: float
    document_discovery_rate: float
    page_discovery_rate: float | None
    unauthorized_leak_total: int
    refusal_accuracy: float | None
    mean_embedding_latency_ms: float
    p95_retrieval_latency_ms: float
    mean_retrieval_latency_ms: float
    mean_rerank_latency_ms: float
    reranker_active: bool
    reranker_provider: str
    mean_generation_latency_ms: float | None
    peak_rss_mb: float
    cases: tuple[CaseResult, ...] = field(default_factory=tuple)


def get_peak_rss_mb() -> float:
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = (1024 * 1024) if sys.platform == "darwin" else 1024
    return round(raw / divisor, 2)


def compute_ndcg_at_k(ranked_doc_ids: list[uuid.UUID], relevant_doc_ids: set[uuid.UUID], k: int) -> float:
    """Compute binary document-level nDCG@K preserving first-seen deduplicated doc ranking."""
    if not relevant_doc_ids or k <= 0:
        return 0.0
    seen: set[uuid.UUID] = set()
    dcg = 0.0
    pos = 0
    for did in ranked_doc_ids:
        if did in seen:
            continue
        seen.add(did)
        pos += 1
        if pos > k:
            break
        if did in relevant_doc_ids:
            dcg += 1.0 / math.log2(pos + 1)

    ideal_hits = min(len(relevant_doc_ids), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    return round(dcg / idcg, 4) if idcg > 0 else 0.0


def evaluate_retrieval_case(
    db: Session,
    *,
    case: EvaluationCase,
    mode: SearchMode,
    settings: Settings,
    top_k: int,
    embedding_provider: EmbeddingProvider,
    llm_provider: LLMProvider | None = None,
    reranker_provider: RerankerProvider | None = None,
    evaluate_chat: bool = False,
) -> tuple[CaseResult, str]:
    outcome = execute_authorized_search(
        db,
        actor=case.actor,
        query=case.query,
        settings=settings,
        mode=mode,
        filters=RetrievalFilters(),
        top_k=top_k,
        record_history=False,
        embedding_provider=embedding_provider,
        reranker_provider=reranker_provider,
    )
    retrieved_doc_ids = tuple(c.document_id for c in outcome.chunks)
    retrieved_pages = tuple(c.page_start for c in outcome.chunks)

    # Deduplicate document IDs in ranked order for document discovery metrics
    unique_ranked_docs: list[uuid.UUID] = []
    for did in retrieved_doc_ids:
        if did not in unique_ranked_docs:
            unique_ranked_docs.append(did)

    expected_set = set(case.expected_doc_ids)
    forbidden_set = set(case.forbidden_doc_ids)
    leak_count = sum(1 for did in retrieved_doc_ids if did in forbidden_set)

    if expected_set:
        hits = [did for did in unique_ranked_docs if did in expected_set]
        recall = round(len(hits) / len(expected_set), 4)
        precision = round(
            sum(1 for did in retrieved_doc_ids if did in expected_set) / max(len(retrieved_doc_ids), 1),
            4,
        )
        rr = next(
            (round(1.0 / idx, 4) for idx, did in enumerate(unique_ranked_docs, start=1) if did in expected_set),
            0.0,
        )
        ndcg = compute_ndcg_at_k(unique_ranked_docs, expected_set, top_k)
        discovered = len(hits) > 0
    else:
        recall = 1.0 if leak_count == 0 else 0.0
        precision = 1.0 if len(retrieved_doc_ids) == 0 else 0.0
        rr = 0.0
        ndcg = 1.0 if leak_count == 0 else 0.0
        discovered = False

    page_discovered: bool | None = None
    if case.expected_page is not None:
        page_discovered = any(
            c.document_id in expected_set
            and c.page_start is not None
            and (c.page_start <= case.expected_page <= (c.page_end or c.page_start))
            for c in outcome.chunks
        )

    grounded: bool | None = None
    citations_valid: bool | None = None
    refusal_correct: bool | None = None
    gen_ms: int | None = None

    if evaluate_chat and mode == "hybrid" and llm_provider is not None:
        ans = answer_question_with_rag(
            db,
            actor=case.actor,
            question=case.query,
            settings=settings,
            mode="hybrid",
            embedding_provider=embedding_provider,
            llm_provider=llm_provider,
            reranker_provider=reranker_provider,
        )
        grounded = ans.grounded
        gen_ms = ans.latency_ms
        cited_docs = {c.document_id for c in ans.citations}
        citations_valid = not bool(cited_docs & forbidden_set)
        if case.expect_answerable:
            refusal_correct = ans.grounded and bool(cited_docs & expected_set) and citations_valid
        else:
            refusal_correct = (not ans.grounded) and (len(ans.citations) == 0)

    res = CaseResult(
        case_id=case.case_id,
        category=case.category,
        mode=mode,
        retrieved_doc_ids=retrieved_doc_ids,
        retrieved_pages=retrieved_pages,
        recall_at_k=recall,
        precision_at_k=precision,
        reciprocal_rank=rr,
        ndcg_at_k=ndcg,
        document_discovered=discovered,
        page_discovered=page_discovered,
        unauthorized_leak_count=leak_count,
        embedding_latency_ms=outcome.embedding_latency_ms,
        retrieval_latency_ms=outcome.retrieval_latency_ms,
        rerank_latency_ms=outcome.rerank_latency_ms,
        reranker_active=outcome.reranker_active,
        grounded=grounded,
        citations_valid=citations_valid,
        refusal_correct=refusal_correct,
        generation_latency_ms=gen_ms,
    )
    return res, outcome.reranker_provider


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(math.ceil(0.95 * len(ordered))) - 1))
    return round(ordered[idx], 2)


def run_rag_evaluation_benchmark(
    db: Session,
    *,
    cases: list[EvaluationCase],
    settings: Settings,
    embedding_provider: EmbeddingProvider,
    llm_provider: LLMProvider | None = None,
    reranker_provider: RerankerProvider | None = None,
    top_k: int = 5,
    modes: tuple[SearchMode, ...] = ("semantic", "keyword", "hybrid"),
    evaluate_chat: bool = True,
) -> dict[SearchMode, ModeBenchmarkSummary]:
    """Run controlled comparative evaluation across semantic, keyword, and hybrid modes."""
    reports: dict[SearchMode, ModeBenchmarkSummary] = {}
    t_bench_start = time.perf_counter()

    for mode in modes:
        mode_cases: list[CaseResult] = []
        last_reranker_provider = "hybrid_rrf_baseline"
        for case in cases:
            if mode not in case.mode_overrides:
                continue
            res, rr_provider = evaluate_retrieval_case(
                db,
                case=case,
                mode=mode,
                settings=settings,
                top_k=top_k,
                embedding_provider=embedding_provider,
                llm_provider=llm_provider,
                reranker_provider=reranker_provider,
                evaluate_chat=evaluate_chat,
            )
            mode_cases.append(res)
            last_reranker_provider = rr_provider

        answerable = [c for c, src in zip(mode_cases, [x for x in cases if mode in x.mode_overrides], strict=True) if src.expect_answerable]
        page_cases = [c.page_discovered for c in mode_cases if c.page_discovered is not None]
        refusal_cases = [c.refusal_correct for c in mode_cases if c.refusal_correct is not None]
        gen_latencies = [float(c.generation_latency_ms) for c in mode_cases if c.generation_latency_ms is not None]
        ret_latencies = [c.retrieval_latency_ms for c in mode_cases]
        emb_latencies = [c.embedding_latency_ms for c in mode_cases]
        rr_latencies = [c.rerank_latency_ms for c in mode_cases]

        reports[mode] = ModeBenchmarkSummary(
            mode=mode,
            query_count=len(mode_cases),
            answerable_count=len(answerable),
            mean_recall_at_k=round(statistics.fmean(c.recall_at_k for c in answerable), 4) if answerable else 0.0,
            mean_precision_at_k=round(statistics.fmean(c.precision_at_k for c in answerable), 4) if answerable else 0.0,
            mrr=round(statistics.fmean(c.reciprocal_rank for c in answerable), 4) if answerable else 0.0,
            mean_ndcg_at_k=round(statistics.fmean(c.ndcg_at_k for c in answerable), 4) if answerable else 0.0,
            document_discovery_rate=round(
                sum(1 for c in answerable if c.document_discovered) / len(answerable), 4
            ) if answerable else 0.0,
            page_discovery_rate=round(
                sum(1 for hit in page_cases if hit) / len(page_cases), 4
            ) if page_cases else None,
            unauthorized_leak_total=sum(c.unauthorized_leak_count for c in mode_cases),
            refusal_accuracy=round(
                sum(1 for ok in refusal_cases if ok) / len(refusal_cases), 4
            ) if refusal_cases else None,
            mean_embedding_latency_ms=round(statistics.fmean(emb_latencies), 2) if emb_latencies else 0.0,
            p95_retrieval_latency_ms=_p95(ret_latencies),
            mean_retrieval_latency_ms=round(statistics.fmean(ret_latencies), 2) if ret_latencies else 0.0,
            mean_rerank_latency_ms=round(statistics.fmean(rr_latencies), 2) if rr_latencies else 0.0,
            reranker_active=any(c.reranker_active for c in mode_cases),
            reranker_provider=last_reranker_provider,
            mean_generation_latency_ms=round(statistics.fmean(gen_latencies), 2) if gen_latencies else None,
            peak_rss_mb=get_peak_rss_mb(),
            cases=tuple(mode_cases),
        )

    del t_bench_start
    return reports
