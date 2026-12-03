from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DocumentVersionSummary(BaseModel):
    id: uuid.UUID
    version_number: int
    original_filename: str
    detected_mime: str
    file_ext: str
    size_bytes: int
    sha256_hash: str
    malware_scan_status: str
    processing_status: str
    extraction_method: str | None
    page_count: int | None
    text_char_count: int
    created_at: datetime


class IngestionJobSummary(BaseModel):
    id: uuid.UUID
    status: str
    current_stage: str
    progress_pct: int
    error_category: str | None = None
    error_detail: str | None = None
    updated_at: datetime | None = None


class DocumentListItem(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    department_id: uuid.UUID | None
    owner_id: uuid.UUID
    title: str
    original_filename: str
    category: str | None = None
    owner_name: str | None = None
    department_name: str | None = None
    department_code: str | None = None
    classification_level: str
    status: str
    legal_hold: bool
    created_at: datetime
    updated_at: datetime
    current_version: DocumentVersionSummary | None
    latest_ingestion_job: IngestionJobSummary | None = None


class DocumentListResponse(BaseModel):
    items: list[DocumentListItem]
    total: int
    limit: int
    offset: int


class DocumentDetailResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    department_id: uuid.UUID | None
    owner_id: uuid.UUID
    title: str
    original_filename: str
    category: str | None = None
    owner_name: str | None = None
    department_name: str | None = None
    department_code: str | None = None
    classification_level: str
    status: str
    legal_hold: bool
    created_at: datetime
    updated_at: datetime
    current_version: DocumentVersionSummary | None
    latest_ingestion_job: IngestionJobSummary | None = None
    text: str | None = None
    truncated: bool = False
    fields: dict[str, Any] | None = None


class DocumentStatsResponse(BaseModel):
    total_accessible: int
    indexed_count: int
    processing_count: int
    failed_count: int
    quarantined_count: int
    can_view_quarantined: bool


class ShareUserSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    department_id: uuid.UUID | None = None


class ShareDepartmentSummary(BaseModel):
    id: uuid.UUID
    name: str
    code: str


class ShareGroupSummary(BaseModel):
    id: uuid.UUID
    name: str
    department_id: uuid.UUID | None = None


class SharePrincipalsResponse(BaseModel):
    users: list[ShareUserSummary]
    departments: list[ShareDepartmentSummary]
    groups: list[ShareGroupSummary]


class DocumentPolicyCreateRequest(BaseModel):
    principal_type: str = Field(pattern="^(user|department|group|role|org)$")
    principal_id: uuid.UUID
    permission: str = Field(pattern="^(read|write|manage|delete)$")


class DocumentPolicyResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    principal_type: str
    principal_id: uuid.UUID
    permission: str
    granted_by: uuid.UUID
    created_at: datetime
