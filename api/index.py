from __future__ import annotations

import os
from pathlib import Path
import sys
import threading

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import Request  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import get_logger  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import build_engine, get_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.auth import Department, Organization, RoleName, User  # noqa: E402
from app.services.auth_service import get_role_by_name  # noqa: E402

logger = get_logger(__name__)
HEAD_REVISION = "0004_stored_blobs"

_bootstrap_lock = threading.Lock()
_bootstrap_done = False


def _ensure_serverless_bootstrap() -> None:
    """Ensure Postgres schema is migrated to head and optional initial admin exists."""
    global _bootstrap_done
    if _bootstrap_done:
        return

    settings = get_settings()
    if settings.app_env == "test":
        _bootstrap_done = True
        return
    if not (os.getenv("VERCEL") or settings.serverless_sync_ingestion):
        _bootstrap_done = True
        return

    with _bootstrap_lock:
        if _bootstrap_done:
            return
        migration_url = os.getenv("DATABASE_URL_UNPOOLED") or settings.database_url
        engine = build_engine(migration_url)
        try:
            with engine.connect() as conn:
                has_alembic = bool(
                    conn.execute(
                        text(
                            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                            "WHERE table_schema = 'public' AND table_name = 'alembic_version')"
                        )
                    ).scalar()
                )
                current_rev = (
                    conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
                    if has_alembic
                    else None
                )
                if current_rev != HEAD_REVISION:
                    conn.execute(text("SELECT pg_advisory_lock(84291042)"))
                    try:
                        conn.commit()
                        has_alembic_locked = bool(
                            conn.execute(
                                text(
                                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                                    "WHERE table_schema = 'public' AND table_name = 'alembic_version')"
                                )
                            ).scalar()
                        )
                        current_locked = (
                            conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
                            if has_alembic_locked
                            else None
                        )
                        if current_locked != HEAD_REVISION:
                            from alembic import command
                            from alembic.config import Config

                            cfg = Config(str(BACKEND_DIR / "alembic.ini"))
                            cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
                            command.upgrade(cfg, "head")
                    finally:
                        try:
                            conn.execute(text("SELECT pg_advisory_unlock(84291042)"))
                            conn.commit()
                        except Exception:
                            pass

            admin_email = (os.getenv("BOOTSTRAP_ADMIN_EMAIL") or "").strip().lower()
            admin_password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD") or ""
            if admin_email and len(admin_password) >= settings.min_password_length:
                session_factory = get_session_factory(settings)
                with session_factory() as db:
                    user_count = int(db.scalar(select(func.count(User.id))) or 0)
                    if user_count == 0:
                        org_slug = (os.getenv("BOOTSTRAP_ORG_SLUG") or "default").strip().lower()
                        org_name = (os.getenv("BOOTSTRAP_ORG_NAME") or "Default Enterprise").strip()
                        dept_code = (os.getenv("BOOTSTRAP_DEPT_CODE") or "GEN").strip().upper()
                        dept_name = (os.getenv("BOOTSTRAP_DEPT_NAME") or "General Operations").strip()

                        org = db.scalars(select(Organization).where(Organization.slug == org_slug)).first()
                        if org is None:
                            org = Organization(name=org_name, slug=org_slug)
                            db.add(org)
                            db.flush()
                        dept = db.scalars(
                            select(Department).where(Department.org_id == org.id, Department.code == dept_code)
                        ).first()
                        if dept is None:
                            dept = Department(org_id=org.id, name=dept_name, code=dept_code)
                            db.add(dept)
                            db.flush()
                        role = get_role_by_name(db, RoleName.SYSTEM_ADMIN.value)
                        user = User(
                            org_id=org.id,
                            department_id=dept.id,
                            role_id=role.id,
                            email=admin_email,
                            full_name=(os.getenv("BOOTSTRAP_ADMIN_NAME") or "System Administrator").strip(),
                            password_hash=hash_password(admin_password, min_length=settings.min_password_length),
                        )
                        db.add(user)
                        db.commit()
            _bootstrap_done = True
        except Exception as exc:
            logger.warning("serverless_bootstrap_deferred", exc_type=exc.__class__.__name__)
        finally:
            engine.dispose()


app = create_app()


@app.middleware("http")
async def _serverless_init_middleware(request: Request, call_next):
    if request.url.path != "/api/v1/health/live" and not _bootstrap_done:
        _ensure_serverless_bootstrap()
    return await call_next(request)
