from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class UserProfileResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    department_id: uuid.UUID | None
    role: str
    email: str
    full_name: str
    is_active: bool
    organization_name: str | None = None
    organization_slug: str | None = None
    department_name: str | None = None
    department_code: str | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)


class UserPreferencesUpdateRequest(BaseModel):
    onboarding_completed: bool | None = None
    preferred_search_mode: Literal["hybrid", "semantic", "keyword"] | None = None
    show_technical_details: bool | None = None
    default_classification: Literal["public_internal", "department", "confidential", "restricted"] | None = None


class UserPreferencesResponse(BaseModel):
    preferences: dict[str, Any] = Field(default_factory=dict)


class AuthSessionResponse(BaseModel):
    user: UserProfileResponse
    csrf_token: str


class PasswordResetRequestBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class PasswordResetConfirmBody(BaseModel):
    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=12, max_length=256)


class MessageResponse(BaseModel):
    message: str


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    role_name: str = Field(min_length=3, max_length=64)
    department_id: uuid.UUID | None = None


class CreateDepartmentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=64)


class DepartmentResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    code: str
    created_at: datetime


class CreateGroupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    department_id: uuid.UUID | None = None


class GroupResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    department_id: uuid.UUID | None
    name: str
    created_at: datetime


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    event_type: str
    resource_type: str
    resource_id: str | None
    outcome: str
    ip_address: str | None
    request_id: str | None
    details_json: dict
    created_at: datetime


class RoleSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    permissions: list[str]


class ClassificationRuleResponse(BaseModel):
    level: str
    label: str
    summary: str
    access_rule: str


class AdminOverviewResponse(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    retention_days: int
    users_count: int
    departments_count: int
    groups_count: int
    documents_count: int
    indexed_jobs: int
    active_jobs: int
    failed_jobs: int
    quarantined_documents: int
    roles: list[RoleSummaryResponse]
    classification_rules: list[ClassificationRuleResponse]


class AdminIngestionJobResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    version_number: int
    status: str
    current_stage: str
    progress_pct: int
    attempt_count: int
    error_category: str | None = None
    error_detail: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
