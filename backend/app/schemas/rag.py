from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RetrievalFiltersRequest(BaseModel):
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    department_id: uuid.UUID | None = None
    category: str | None = Field(default=None, max_length=120)
    classification_level: str | None = Field(
        default=None,
        pattern="^(public_internal|department|confidential|restricted)$",
    )
    element_type: str | None = Field(default=None, max_length=32)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    top_k: int | None = Field(default=None, ge=1, le=50)
    filters: RetrievalFiltersRequest | None = None


class SearchHitResponse(BaseModel):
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
    snippet: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    sheet_name: str | None
    row_start: int | None
    row_end: int | None
    element_type: str
    vector_score: float | None = None
    keyword_score: float | None = None
    rrf_score: float
    rerank_score: float | None = None
    document_url: str
    download_url: str


class SearchResponse(BaseModel):
    query: str
    mode: str
    results: list[SearchHitResponse]
    total: int
    embedding_latency_ms: float
    retrieval_latency_ms: float
    rerank_latency_ms: float
    reranker_active: bool
    reranker_provider: str
    reranker_reason: str | None = None
    semantic_candidate_count: int
    keyword_candidate_count: int


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    filters: RetrievalFiltersRequest | None = None


class CitationResponse(BaseModel):
    chunk_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    document_version_id: uuid.UUID | None = None
    filename: str
    document_title: str
    version_number: int | None = None
    page_start: int | None = None
    page_end: int | None = None
    section_path: str | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    snippet: str
    document_url: str | None = None
    download_url: str | None = None
    accessible: bool = True


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    answer: str
    grounded: bool
    confidence: str
    conflicts_detected: list[str]
    citations: list[CitationResponse]
    retrieval_metadata: dict[str, Any]
    model_used: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int


class ConversationCreateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    scope_document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class ConversationSummaryResponse(BaseModel):
    id: uuid.UUID
    title: str
    scope_document_ids: list[uuid.UUID] | None
    created_at: datetime
    updated_at: datetime


class ChatMessageResponse(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[CitationResponse]
    retrieval_metadata: dict[str, Any]
    model_used: str | None = None
    latency_ms: int | None = None
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    id: uuid.UUID
    title: str
    scope_document_ids: list[uuid.UUID] | None
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageResponse]


class IngestionJobResponse(BaseModel):
    id: uuid.UUID
    document_version_id: uuid.UUID
    celery_task_id: str | None = None
    status: str
    current_stage: str
    progress_pct: int
    attempt_count: int
    max_attempts: int
    error_category: str | None = None
    error_detail: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class SearchHistoryItemResponse(BaseModel):
    id: uuid.UUID
    query_text: str
    search_mode: str
    result_count: int
    latency_ms: int
    created_at: datetime
