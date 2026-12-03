from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import (
    get_client_ip,
    get_current_user,
    get_db_session,
    get_settings_from_request,
    require_roles,
)
from app.core.exceptions import AuthorizationDeniedError, ConflictError, ValidationRejectedError
from app.core.security import hash_password
from app.models.audit import AuditLog
from app.models.auth import Department, Group, GroupMembership, Organization, Role, RoleName, User
from app.models.document import Document, DocumentVersion
from app.models.ingestion import IngestionJob
from app.repositories.document_repo import AuthContext
from app.schemas.auth import (
    AdminIngestionJobResponse,
    AdminOverviewResponse,
    AuditLogResponse,
    ClassificationRuleResponse,
    CreateDepartmentRequest,
    CreateGroupRequest,
    CreateUserRequest,
    DepartmentResponse,
    GroupResponse,
    MessageResponse,
    RoleSummaryResponse,
    UserProfileResponse,
)
from app.services.audit_service import record_audit_event
from app.services.auth_service import get_role_by_name

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserProfileResponse])
def list_users(
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN, RoleName.READ_ONLY_AUDITOR)),
    db: Session = Depends(get_db_session),
) -> list[UserProfileResponse]:
    stmt = select(User).options(joinedload(User.role)).where(User.org_id == auth.org_id)
    if auth.role_name == RoleName.DEPARTMENT_ADMIN.value:
        stmt = stmt.where(User.department_id == auth.department_id)
    users = list(db.scalars(stmt.order_by(User.created_at.desc())).all())
    return [
        UserProfileResponse(
            id=u.id,
            org_id=u.org_id,
            department_id=u.department_id,
            role=u.role.name,
            email=u.email,
            full_name=u.full_name,
            is_active=u.is_active,
        )
        for u in users
    ]


@router.post("/users", response_model=UserProfileResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    request: Request,
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN)),
    db: Session = Depends(get_db_session),
) -> UserProfileResponse:
    settings = get_settings_from_request(request)
    if auth.role_name == RoleName.DEPARTMENT_ADMIN.value:
        if payload.role_name not in {RoleName.EMPLOYEE.value, RoleName.DOCUMENT_MANAGER.value}:
            raise AuthorizationDeniedError("Department administrators may only create employee or document_manager users.")
        if payload.department_id is not None and payload.department_id != auth.department_id:
            raise AuthorizationDeniedError("Department administrators cannot assign users to another department.")
        target_dept_id = auth.department_id
    else:
        target_dept_id = payload.department_id

    if target_dept_id is not None:
        dept = db.scalars(
            select(Department).where(Department.id == target_dept_id, Department.org_id == auth.org_id)
        ).first()
        if dept is None:
            raise ValidationRejectedError("Department does not exist in your organization.", code="invalid_department", status_code=400)

    normalized_email = payload.email.strip().lower()
    if db.scalars(select(User.id).where(User.email == normalized_email)).first() is not None:
        raise ConflictError("A user with that email already exists.")

    role = get_role_by_name(db, payload.role_name)
    user = User(
        org_id=auth.org_id,
        department_id=target_dept_id,
        role_id=role.id,
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password, min_length=settings.min_password_length),
    )
    db.add(user)
    db.flush()
    record_audit_event(
        db,
        event_type="admin.user.created",
        resource_type="user",
        resource_id=str(user.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"role": role.name, "department_id": str(target_dept_id) if target_dept_id else None},
    )
    return UserProfileResponse(
        id=user.id,
        org_id=user.org_id,
        department_id=user.department_id,
        role=role.name,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
    )


@router.get("/departments", response_model=list[DepartmentResponse])
def list_departments(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[DepartmentResponse]:
    depts = list(
        db.scalars(select(Department).where(Department.org_id == auth.org_id).order_by(Department.name.asc())).all()
    )
    return [
        DepartmentResponse(id=d.id, org_id=d.org_id, name=d.name, code=d.code, created_at=d.created_at)
        for d in depts
    ]


@router.post("/departments", response_model=DepartmentResponse, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: CreateDepartmentRequest,
    request: Request,
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN)),
    db: Session = Depends(get_db_session),
) -> DepartmentResponse:
    code = payload.code.strip().upper()
    exists_dept = db.scalars(
        select(Department).where(Department.org_id == auth.org_id, Department.code == code)
    ).first()
    if exists_dept is not None:
        raise ConflictError("Department code already exists.")

    dept = Department(org_id=auth.org_id, name=payload.name.strip(), code=code)
    db.add(dept)
    db.flush()
    record_audit_event(
        db,
        event_type="admin.department.created",
        resource_type="department",
        resource_id=str(dept.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
        details={"code": code},
    )
    return DepartmentResponse(id=dept.id, org_id=dept.org_id, name=dept.name, code=dept.code, created_at=dept.created_at)


@router.post("/groups", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateGroupRequest,
    request: Request,
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN)),
    db: Session = Depends(get_db_session),
) -> GroupResponse:
    dept_id = auth.department_id if auth.role_name == RoleName.DEPARTMENT_ADMIN.value else payload.department_id
    if db.scalars(select(Group).where(Group.org_id == auth.org_id, Group.name == payload.name.strip())).first() is not None:
        raise ConflictError("Group name already exists.")
    group = Group(org_id=auth.org_id, department_id=dept_id, name=payload.name.strip())
    db.add(group)
    db.flush()
    record_audit_event(
        db,
        event_type="admin.group.created",
        resource_type="group",
        resource_id=str(group.id),
        org_id=auth.org_id,
        actor_user_id=auth.user_id,
        outcome="success",
        ip_address=get_client_ip(request),
    )
    return GroupResponse(id=group.id, org_id=group.org_id, department_id=group.department_id, name=group.name, created_at=group.created_at)


@router.post("/groups/{group_id}/members/{user_id}", response_model=MessageResponse)
def add_group_member(
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN)),
    db: Session = Depends(get_db_session),
) -> MessageResponse:
    group = db.scalars(select(Group).where(Group.id == group_id, Group.org_id == auth.org_id)).first()
    target_user = db.scalars(select(User).where(User.id == user_id, User.org_id == auth.org_id)).first()
    if group is None or target_user is None:
        raise ValidationRejectedError("Group or user does not exist in your organization.", code="not_found", status_code=404)
    if auth.role_name == RoleName.DEPARTMENT_ADMIN.value and group.department_id != auth.department_id:
        raise AuthorizationDeniedError("Cannot modify groups outside your department.")
    existing = db.scalars(
        select(GroupMembership).where(GroupMembership.group_id == group.id, GroupMembership.user_id == target_user.id)
    ).first()
    if existing is None:
        db.add(GroupMembership(group_id=group.id, user_id=target_user.id))
        record_audit_event(
            db,
            event_type="admin.group.member_added",
            resource_type="group",
            resource_id=str(group.id),
            org_id=auth.org_id,
            actor_user_id=auth.user_id,
            outcome="success",
            ip_address=get_client_ip(request),
            details={"member_user_id": str(target_user.id)},
        )
    return MessageResponse(message="Group membership ensured.")


@router.get("/audit-logs", response_model=list[AuditLogResponse])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.READ_ONLY_AUDITOR)),
    db: Session = Depends(get_db_session),
) -> list[AuditLogResponse]:
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.org_id == auth.org_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return [
        AuditLogResponse(
            id=r.id,
            org_id=r.org_id,
            actor_user_id=r.actor_user_id,
            event_type=r.event_type,
            resource_type=r.resource_type,
            resource_id=r.resource_id,
            outcome=r.outcome,
            ip_address=r.ip_address,
            request_id=r.request_id,
            details_json=r.details_json,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/groups", response_model=list[GroupResponse])
def list_groups(
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN, RoleName.READ_ONLY_AUDITOR)),
    db: Session = Depends(get_db_session),
) -> list[GroupResponse]:
    stmt = select(Group).where(Group.org_id == auth.org_id)
    if auth.role_name == RoleName.DEPARTMENT_ADMIN.value and auth.department_id is not None:
        stmt = stmt.where(or_(Group.department_id == auth.department_id, Group.department_id.is_(None)))
    rows = list(db.scalars(stmt.order_by(Group.name.asc())).all())
    return [
        GroupResponse(
            id=g.id,
            org_id=g.org_id,
            department_id=g.department_id,
            name=g.name,
            created_at=g.created_at,
        )
        for g in rows
    ]


@router.get("/jobs", response_model=list[AdminIngestionJobResponse])
def list_ingestion_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN, RoleName.READ_ONLY_AUDITOR)),
    db: Session = Depends(get_db_session),
) -> list[AdminIngestionJobResponse]:
    stmt = (
        select(IngestionJob, DocumentVersion, Document)
        .join(DocumentVersion, IngestionJob.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .where(IngestionJob.org_id == auth.org_id, Document.deleted_at.is_(None))
        .order_by(IngestionJob.created_at.desc())
        .limit(limit)
    )
    if auth.role_name == RoleName.DEPARTMENT_ADMIN.value and auth.department_id is not None:
        stmt = stmt.where(Document.department_id == auth.department_id)
    rows = db.execute(stmt).all()
    return [
        AdminIngestionJobResponse(
            id=job.id,
            document_id=doc.id,
            document_title=doc.title,
            filename=ver.original_filename,
            version_number=ver.version_number,
            status=job.status,
            current_stage=job.current_stage,
            progress_pct=job.progress_pct,
            attempt_count=job.attempt_count,
            error_category=job.error_category,
            error_detail=job.error_detail,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )
        for job, ver, doc in rows
    ]


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(
    auth: AuthContext = Depends(require_roles(RoleName.SYSTEM_ADMIN, RoleName.DEPARTMENT_ADMIN, RoleName.READ_ONLY_AUDITOR)),
    db: Session = Depends(get_db_session),
) -> AdminOverviewResponse:
    org = db.get(Organization, auth.org_id)
    roles = list(db.scalars(select(Role).order_by(Role.name.asc())).all())
    users_count = int(db.scalar(select(func.count(User.id)).where(User.org_id == auth.org_id)) or 0)
    depts_count = int(db.scalar(select(func.count(Department.id)).where(Department.org_id == auth.org_id)) or 0)
    groups_count = int(db.scalar(select(func.count(Group.id)).where(Group.org_id == auth.org_id)) or 0)
    docs_count = int(
        db.scalar(select(func.count(Document.id)).where(Document.org_id == auth.org_id, Document.deleted_at.is_(None)))
        or 0
    )
    quarantined_docs = int(
        db.scalar(
            select(func.count(Document.id)).where(
                Document.org_id == auth.org_id,
                Document.deleted_at.is_(None),
                Document.status == "quarantined",
            )
        )
        or 0
    )
    indexed_jobs = int(
        db.scalar(select(func.count(IngestionJob.id)).where(IngestionJob.org_id == auth.org_id, IngestionJob.status == "indexed"))
        or 0
    )
    active_jobs = int(
        db.scalar(
            select(func.count(IngestionJob.id)).where(
                IngestionJob.org_id == auth.org_id,
                IngestionJob.status.in_(["queued", "running"]),
            )
        )
        or 0
    )
    failed_jobs = int(
        db.scalar(select(func.count(IngestionJob.id)).where(IngestionJob.org_id == auth.org_id, IngestionJob.status == "failed"))
        or 0
    )
    return AdminOverviewResponse(
        organization_id=auth.org_id,
        organization_name=org.name if org else "Organization",
        organization_slug=org.slug if org else "org",
        retention_days=org.retention_days if org else 365,
        users_count=users_count,
        departments_count=depts_count,
        groups_count=groups_count,
        documents_count=docs_count,
        indexed_jobs=indexed_jobs,
        active_jobs=active_jobs,
        failed_jobs=failed_jobs,
        quarantined_documents=quarantined_docs,
        roles=[
            RoleSummaryResponse(
                id=r.id,
                name=r.name,
                description=r.description or r.name.replace("_", " ").title(),
                permissions=[str(p) for p in (r.permissions_json or [])],
            )
            for r in roles
        ],
        classification_rules=[
            ClassificationRuleResponse(
                level="public_internal",
                label="Company Internal",
                summary="General internal company documents for all authenticated employees in this organization.",
                access_rule="Readable by all active employees inside the organization.",
            ),
            ClassificationRuleResponse(
                level="department",
                label="Department",
                summary="Operational documents intended for members of a single department.",
                access_rule="Readable by department members, owners, department/system admins, and explicit grant recipients.",
            ),
            ClassificationRuleResponse(
                level="confidential",
                label="Confidential",
                summary="Sensitive business files such as legal agreements or financial terms.",
                access_rule="Restricted to owners, department admins (within their dept), system admins, auditors, and explicit grants.",
            ),
            ClassificationRuleResponse(
                level="restricted",
                label="Restricted",
                summary="Highest-sensitivity records requiring explicit access grants.",
                access_rule="Strict deny by default; accessible only to owners, system admins, and explicit document ACL grants.",
            ),
        ],
    )
