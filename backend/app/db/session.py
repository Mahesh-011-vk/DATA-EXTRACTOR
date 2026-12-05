from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache
import os

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings


def _configure_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def normalize_database_url(database_url: str) -> str:
    """Normalize standard PostgreSQL URLs to the psycopg v3 SQLAlchemy driver."""
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


def build_engine(database_url: str, echo: bool = False) -> Engine:
    normalized_url = normalize_database_url(database_url)
    connect_args: dict[str, object] = {}
    engine_kwargs: dict[str, object] = {}
    if normalized_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    elif normalized_url.startswith("postgresql+psycopg") and (
        "-pooler." in normalized_url or os.getenv("VERCEL")
    ):
        # Neon PgBouncer transaction pooling rejects auto-prepared psycopg3 statements.
        connect_args["prepare_threshold"] = None
        if os.getenv("VERCEL"):
            engine_kwargs["poolclass"] = NullPool
    engine = create_engine(
        normalized_url,
        echo=echo,
        pool_pre_ping=True,
        connect_args=connect_args,
        **engine_kwargs,
    )
    if normalized_url.startswith("sqlite"):
        _configure_sqlite_pragmas(engine)
    return engine


@lru_cache(maxsize=4)
def get_engine(database_url: str | None = None, echo: bool = False) -> Engine:
    settings = get_settings()
    return build_engine(database_url or settings.database_url, echo=echo or settings.db_echo)


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    cfg = settings or get_settings()
    engine = get_engine(cfg.database_url, cfg.db_echo)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_health(db: Session) -> dict[str, object]:
    """Verify database connectivity and pgvector availability on PostgreSQL."""
    db.execute(text("SELECT 1"))
    dialect = db.bind.dialect.name if db.bind is not None else "unknown"
    pgvector_ready = False
    if dialect == "postgresql":
        row = db.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        ).first()
        pgvector_ready = row is not None
    return {
        "status": "ok",
        "dialect": dialect,
        "pgvector": pgvector_ready if dialect == "postgresql" else "not_applicable_non_postgres",
    }
