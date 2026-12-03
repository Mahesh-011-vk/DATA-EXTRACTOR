from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, time, timezone

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.auth import RoleName
from app.models.document import Document, DocumentAccessPolicy, DocumentVersion
from app.models.ingestion import IngestionJob


@dataclass(frozen=True, slots=True)
class AuthContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    department_id: uuid.UUID | None
    role_id: uuid.UUID
    role_name: str
    group_ids: tuple[uuid.UUID, ...]
    email: str
    full_name: str
    session_id: uuid.UUID | None = None
    csrf_token_hash: str | None = None
    is_anonymous_legacy: bool = False


class DocumentRepository:
    """Repository enforcing mandatory organization, department, and document ACL SQL filters."""

    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def build_read_acl_clause(actor: AuthContext):  # type: ignore[no-untyped-def]
        policy_principals = [
            and_(DocumentAccessPolicy.principal_type == "user", DocumentAccessPolicy.principal_id == actor.user_id),
            and_(DocumentAccessPolicy.principal_type == "role", DocumentAccessPolicy.principal_id == actor.role_id),
            and_(DocumentAccessPolicy.principal_type == "org", DocumentAccessPolicy.principal_id == actor.org_id),
        ]
        if actor.department_id is not None:
            policy_principals.append(
                and_(
                    DocumentAccessPolicy.principal_type == "department",
                    DocumentAccessPolicy.principal_id == actor.department_id,
                )
            )
        if actor.group_ids:
            policy_principals.append(
                and_(
                    DocumentAccessPolicy.principal_type == "group",
                    DocumentAccessPolicy.principal_id.in_(actor.group_ids),
                )
            )

        has_read_policy = exists(
            select(DocumentAccessPolicy.id).where(
                DocumentAccessPolicy.document_id == Document.id,
                DocumentAccessPolicy.permission.in_(["read", "write", "manage", "delete"]),
                or_(*policy_principals),
            )
        )

        base_org_active = and_(
            Document.org_id == actor.org_id,
            Document.deleted_at.is_(None),
        )

        if actor.role_name == RoleName.SYSTEM_ADMIN.value:
            return base_org_active

        if actor.role_name == RoleName.READ_ONLY_AUDITOR.value:
            return and_(
                base_org_active,
                Document.status == "active",
                or_(
                    Document.classification_level != "restricted",
                    has_read_policy,
                ),
            )

        access_checks = [
            Document.owner_id == actor.user_id,
            Document.classification_level == "public_internal",
            has_read_policy,
        ]
        if actor.department_id is not None:
            if actor.role_name == RoleName.DEPARTMENT_ADMIN.value:
                access_checks.append(
                    and_(
                        Document.department_id == actor.department_id,
                        Document.classification_level != "restricted",
                    )
                )
            else:
                access_checks.append(
                    and_(
                        Document.department_id == actor.department_id,
                        Document.classification_level == "department",
                    )
                )

        return and_(base_org_active, Document.status == "active", or_(*access_checks))

    def list_accessible(
        self,
        actor: AuthContext,
        limit: int = 50,
        offset: int = 0,
        search: str | None = None,
        status_filter: str | None = None,
        department_id: uuid.UUID | None = None,
        category: str | None = None,
        classification_level: str | None = None,
        file_ext: str | None = None,
        processing_status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        sort_by: str = "updated_at",
        sort_dir: str = "desc",
    ) -> tuple[list[Document], int]:
        acl = self.build_read_acl_clause(actor)
        filters = [acl]
        if status_filter and actor.role_name == RoleName.SYSTEM_ADMIN.value:
            filters.append(Document.status == status_filter)
        elif not (processing_status == "quarantined" and actor.role_name == RoleName.SYSTEM_ADMIN.value):
            filters.append(Document.status == "active")

        if department_id is not None:
            filters.append(Document.department_id == department_id)
        if category and category.strip():
            filters.append(Document.category.ilike(category.strip()))
        if classification_level and classification_level.strip():
            filters.append(Document.classification_level == classification_level.strip())

        if date_from:
            try:
                dt_start = datetime.combine(datetime.strptime(date_from, "%Y-%m-%d").date(), time.min, tzinfo=timezone.utc)
                filters.append(Document.created_at >= dt_start)
            except ValueError:
                pass
        if date_to:
            try:
                dt_end = datetime.combine(datetime.strptime(date_to, "%Y-%m-%d").date(), time.max, tzinfo=timezone.utc)
                filters.append(Document.created_at <= dt_end)
            except ValueError:
                pass

        if file_ext and file_ext.strip():
            norm_ext = file_ext.strip().lower()
            if not norm_ext.startswith("."):
                norm_ext = f".{norm_ext}"
            filters.append(
                Document.current_version.has(DocumentVersion.file_ext == norm_ext)
            )

        if processing_status and processing_status.strip():
            ps = processing_status.strip().lower()
            if ps == "quarantined":
                filters.append(
                    or_(
                        Document.status == "quarantined",
                        Document.current_version.has(DocumentVersion.malware_scan_status != "clean"),
                    )
                )
            elif ps == "processing":
                filters.append(
                    Document.current_version.has(
                        DocumentVersion.processing_status.in_(
                            ["queued", "extracted", "extracting", "chunking", "embedding", "indexing"]
                        )
                    )
                )
            else:
                filters.append(
                    Document.current_version.has(DocumentVersion.processing_status == ps)
                )

        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    Document.title.ilike(term),
                    Document.original_filename.ilike(term),
                    Document.category.ilike(term),
                )
            )

        sort_col_map = {
            "updated_at": Document.updated_at,
            "created_at": Document.created_at,
            "original_filename": Document.original_filename,
            "classification_level": Document.classification_level,
        }
        order_col = sort_col_map.get(sort_by, Document.updated_at)
        order_expr = order_col.asc() if sort_dir == "asc" else order_col.desc()

        stmt: Select[tuple[Document]] = (
            select(Document)
            .options(joinedload(Document.current_version))
            .where(*filters)
            .order_by(order_expr)
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(Document.id)).where(*filters)
        total = int(self.db.scalar(count_stmt) or 0)
        items = list(self.db.scalars(stmt).unique().all())
        return items, total

    def get_accessible_stats(self, actor: AuthContext) -> dict[str, int | bool]:
        acl = self.build_read_acl_clause(actor)
        rows = list(
            self.db.scalars(
                select(Document).options(joinedload(Document.current_version)).where(acl)
            ).unique().all()
        )
        version_ids = [d.current_version_id for d in rows if d.current_version_id is not None]
        jobs_by_ver: dict[uuid.UUID, IngestionJob] = {}
        if version_ids:
            for job in self.db.scalars(
                select(IngestionJob)
                .where(IngestionJob.document_version_id.in_(version_ids))
                .order_by(IngestionJob.created_at.desc())
            ).all():
                if job.document_version_id not in jobs_by_ver:
                    jobs_by_ver[job.document_version_id] = job

        indexed_count = 0
        processing_count = 0
        failed_count = 0
        quarantined_count = 0
        for doc in rows:
            ver = doc.current_version
            job = jobs_by_ver.get(doc.current_version_id) if doc.current_version_id else None
            if doc.status == "quarantined" or (ver is not None and ver.malware_scan_status != "clean"):
                quarantined_count += 1
                continue
            effective = job.status if job is not None else (ver.processing_status if ver is not None else "queued")
            if effective == "indexed":
                indexed_count += 1
            elif effective == "failed":
                failed_count += 1
            else:
                processing_count += 1

        return {
            "total_accessible": len(rows),
            "indexed_count": indexed_count,
            "processing_count": processing_count,
            "failed_count": failed_count,
            "quarantined_count": quarantined_count,
            "can_view_quarantined": actor.role_name == RoleName.SYSTEM_ADMIN.value,
        }

    def get_accessible(
        self,
        actor: AuthContext,
        document_id: uuid.UUID,
        allow_quarantined_for_admin: bool = False,
    ) -> Document | None:
        acl = self.build_read_acl_clause(actor)
        filters = [Document.id == document_id, acl]
        if not (allow_quarantined_for_admin and actor.role_name == RoleName.SYSTEM_ADMIN.value):
            filters.append(Document.status == "active")
        stmt = select(Document).options(joinedload(Document.current_version)).where(*filters)
        return self.db.scalars(stmt).unique().first()

    def get_by_id_raw(self, document_id: uuid.UUID) -> Document | None:
        stmt = select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        return self.db.scalars(stmt).first()

    def has_permission(self, actor: AuthContext, doc: Document, required: str) -> bool:
        """Evaluate write/manage/delete permissions for an already org-scoped document."""
        if doc.org_id != actor.org_id or doc.deleted_at is not None:
            return False
        if actor.role_name == RoleName.READ_ONLY_AUDITOR.value:
            return False
        if actor.role_name == RoleName.SYSTEM_ADMIN.value:
            return True
        if doc.owner_id == actor.user_id:
            return True
        if (
            actor.role_name == RoleName.DEPARTMENT_ADMIN.value
            and actor.department_id is not None
            and doc.department_id == actor.department_id
            and doc.classification_level != "restricted"
        ):
            return True

        allowed_perms = {
            "write": ["write", "manage", "delete"],
            "manage": ["manage"],
            "delete": ["delete", "manage"],
        }.get(required, ["manage"])

        principals = [
            and_(DocumentAccessPolicy.principal_type == "user", DocumentAccessPolicy.principal_id == actor.user_id),
            and_(DocumentAccessPolicy.principal_type == "role", DocumentAccessPolicy.principal_id == actor.role_id),
        ]
        if actor.department_id is not None:
            principals.append(
                and_(DocumentAccessPolicy.principal_type == "department", DocumentAccessPolicy.principal_id == actor.department_id)
            )
        if actor.group_ids:
            principals.append(
                and_(DocumentAccessPolicy.principal_type == "group", DocumentAccessPolicy.principal_id.in_(actor.group_ids))
            )

        stmt = select(DocumentAccessPolicy.id).where(
            DocumentAccessPolicy.document_id == doc.id,
            DocumentAccessPolicy.permission.in_(allowed_perms),
            or_(*principals),
        )
        return self.db.scalars(stmt).first() is not None

    def get_usage_bytes(self, org_id: uuid.UUID, user_id: uuid.UUID) -> tuple[int, int]:
        org_bytes = int(
            self.db.scalar(
                select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0))
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(Document.org_id == org_id, Document.deleted_at.is_(None))
            )
            or 0
        )
        user_bytes = int(
            self.db.scalar(
                select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0))
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(
                    Document.org_id == org_id,
                    Document.owner_id == user_id,
                    Document.deleted_at.is_(None),
                )
            )
            or 0
        )
        return org_bytes, user_bytes
