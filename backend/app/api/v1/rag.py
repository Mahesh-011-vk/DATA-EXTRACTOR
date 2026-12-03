from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_current_user,
    get_current_user_with_csrf,
    get_db_session,
    get_embedding_provider_dep,
    get_limiter,
    get_llm_provider_dep,
    get_reranker_provider_dep,
    get_settings_from_request,
)
from app.core.exceptions import ProviderNotConfiguredError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.conversation import ChatMessage, Conversation, SearchHistory
from app.repositories.document_repo import AuthContext
from app.schemas.auth import MessageResponse
from app.schemas.rag import (
    ChatMessageResponse,
    ChatRequest,
    ChatResponse,
    CitationResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    RetrievalFiltersRequest,
    SearchHistoryItemResponse,
    SearchHitResponse,
    SearchRequest,
    SearchResponse,
)
from app.services.ai_providers import EmbeddingProvider, LLMProvider, RerankerProvider
from app.services.audit_service import record_audit_event
from app.services.rag_service import (
    answer_question_with_rag,
    create_conversation,
    filter_citations_by_current_permissions,
    get_owned_conversation_or_404,
)
from app.services.retrieval import RetrievalFilters, execute_authorized_search

router = APIRouter(tags=["rag"])


def _to_retrieval_filters(raw: RetrievalFiltersRequest | None) -> RetrievalFilters:
    if raw is None:
        return RetrievalFilters()
    return RetrievalFilters(
        document_ids=tuple(raw.document_ids),
        department_id=raw.department_id,
        category=raw.category,
        classification_level=raw.classification_level,
        element_type=raw.element_type,
    )


@router.post("/search", response_model=SearchResponse)
def hybrid_search(
    payload: SearchRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_limiter),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider_dep),
    reranker_provider: RerankerProvider = Depends(get_reranker_provider_dep),
) -> SearchResponse:
    settings = get_settings_from_request(request)
    if not settings.rag_enabled:
        raise ProviderNotConfiguredError("RAG search is disabled in configuration.")
    rate_limiter.check(f"rag:search:{auth.user_id}", max_attempts=60, window_seconds=60)

    outcome = execute_authorized_search(
        db,
        actor=auth,
        query=payload.query,
        settings=settings,
        mode=payload.mode,
        filters=_to_retrieval_filters(payload.filters),
        top_k=payload.top_k or settings.rag_top_k,
        record_history=True,
        embedding_provider=embedding_provider,
        reranker_provider=reranker_provider,
    )
    hits = [
        SearchHitResponse(
            chunk_id=c.chunk_id,
            document_id=c.document_id,
            document_version_id=c.document_version_id,
            document_title=c.document_title,
            filename=c.filename,
            version_number=c.version_number,
            classification_level=c.classification_level,
            category=c.category,
            department_id=c.department_id,
            chunk_index=c.chunk_index,
            snippet=c.content[:600],
            page_start=c.page_start,
            page_end=c.page_end,
            section_path=c.section_path,
            sheet_name=c.sheet_name,
            row_start=c.row_start,
            row_end=c.row_end,
            element_type=c.element_type,
            vector_score=c.vector_score,
            keyword_score=c.keyword_score,
            rrf_score=c.rrf_score,
            rerank_score=c.rerank_score,
            document_url=f"/api/v1/documents/{c.document_id}",
            download_url=f"/api/v1/documents/{c.document_id}/download",
        )
        for c in outcome.chunks
    ]
    return SearchResponse(
        query=payload.query.strip(),
        mode=outcome.mode,
        results=hits,
        total=len(hits),
        embedding_latency_ms=outcome.embedding_latency_ms,
        retrieval_latency_ms=outcome.retrieval_latency_ms,
        rerank_latency_ms=outcome.rerank_latency_ms,
        reranker_active=outcome.reranker_active,
        reranker_provider=outcome.reranker_provider,
        reranker_reason=outcome.reranker_reason,
        semantic_candidate_count=outcome.semantic_candidate_count,
        keyword_candidate_count=outcome.keyword_candidate_count,
    )


@router.get("/search/history", response_model=list[SearchHistoryItemResponse])
def get_search_history(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[SearchHistoryItemResponse]:
    rows = list(
        db.scalars(
            select(SearchHistory)
            .where(SearchHistory.org_id == auth.org_id, SearchHistory.user_id == auth.user_id)
            .order_by(SearchHistory.created_at.desc())
            .limit(12)
        ).all()
    )
    return [
        SearchHistoryItemResponse(
            id=row.id,
            query_text=row.query_text,
            search_mode=row.search_mode,
            result_count=row.result_count,
            latency_ms=row.latency_ms,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/chat", response_model=ChatResponse)
def rag_chat(
    payload: ChatRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_limiter),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider_dep),
    llm_provider: LLMProvider = Depends(get_llm_provider_dep),
    reranker_provider: RerankerProvider = Depends(get_reranker_provider_dep),
) -> ChatResponse:
    settings = get_settings_from_request(request)
    if not settings.rag_enabled:
        raise ProviderNotConfiguredError("RAG chat is disabled in configuration.")
    rate_limiter.check(f"rag:chat:{auth.user_id}", max_attempts=30, window_seconds=60)

    res = answer_question_with_rag(
        db,
        actor=auth,
        question=payload.question,
        settings=settings,
        conversation_id=payload.conversation_id,
        mode=payload.mode,
        filters=_to_retrieval_filters(payload.filters),
        ip_address=get_client_ip(request),
        embedding_provider=embedding_provider,
        llm_provider=llm_provider,
        reranker_provider=reranker_provider,
    )
    return ChatResponse(
        conversation_id=res.conversation_id,
        message_id=res.message_id,
        answer=res.answer,
        grounded=res.grounded,
        confidence=res.confidence,
        conflicts_detected=res.conflicts_detected,
        citations=[CitationResponse(**c.to_dict()) for c in res.citations],
        retrieval_metadata=res.retrieval_metadata,
        model_used=res.model_used,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        latency_ms=res.latency_ms,
    )


@router.get("/conversations", response_model=list[ConversationSummaryResponse])
def list_conversations(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[ConversationSummaryResponse]:
    rows = list(
        db.scalars(
            select(Conversation)
            .where(Conversation.org_id == auth.org_id, Conversation.user_id == auth.user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        ).all()
    )
    return [
        ConversationSummaryResponse(
            id=c.id,
            title=c.title,
            scope_document_ids=c.scope_document_ids,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in rows
    ]


@router.post("/conversations", response_model=ConversationSummaryResponse, status_code=status.HTTP_201_CREATED)
def create_conversation_endpoint(
    payload: ConversationCreateRequest,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> ConversationSummaryResponse:
    conv = create_conversation(
        db,
        auth,
        title=payload.title,
        scope_document_ids=payload.scope_document_ids,
    )
    return ConversationSummaryResponse(
        id=conv.id,
        title=conv.title,
        scope_document_ids=conv.scope_document_ids,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> ConversationDetailResponse:
    conv = get_owned_conversation_or_404(db, auth, conversation_id)
    msgs = list(
        db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conv.id, ChatMessage.org_id == auth.org_id)
            .order_by(ChatMessage.created_at.asc())
        ).all()
    )
    rendered: list[ChatMessageResponse] = []
    for msg in msgs:
        raw_cites = msg.citations_json if isinstance(msg.citations_json, list) else []
        checked_cites = (
            filter_citations_by_current_permissions(db, auth, raw_cites)
            if msg.role == "assistant" and raw_cites
            else []
        )
        rendered.append(
            ChatMessageResponse(
                id=msg.id,
                role=msg.role,
                content=msg.content,
                citations=[CitationResponse(**c) for c in checked_cites],
                retrieval_metadata=msg.retrieval_metadata_json or {},
                model_used=msg.model_used,
                latency_ms=msg.latency_ms,
                created_at=msg.created_at,
            )
        )
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        scope_document_ids=conv.scope_document_ids,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=rendered,
    )


@router.delete("/conversations/{conversation_id}", response_model=MessageResponse)
def delete_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_user_with_csrf),
    db: Session = Depends(get_db_session),
) -> MessageResponse:
    conv = get_owned_conversation_or_404(db, auth, conversation_id)
    db.delete(conv)
    db.commit()
    record_audit_event(
        db,
        event_type="rag.conversation.deleted",
        resource_type="conversation",
        resource_id=str(conversation_id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Conversation deleted.")
