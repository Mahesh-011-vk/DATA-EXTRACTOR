from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.db.session import normalize_database_url


def test_normalize_database_url_and_railway_internal_ai() -> None:
    assert normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("postgresql://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("sqlite+pysqlite:///x.db") == "sqlite+pysqlite:///x.db"

    internal = Settings(
        _env_file=None,
        app_env="production",
        secret_key="x" * 40,
        session_cookie_secure=True,
        ollama_base_url="http://ollama.railway.internal:11434",
        allow_external_ai=False,
    )
    assert internal.ollama_base_url == "http://ollama.railway.internal:11434"


def test_production_security_invariants_enforced() -> None:
    # Default secret rejected in production
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, app_env="production", session_cookie_secure=True)

    # Anonymous legacy extract rejected in production
    with pytest.raises(ValidationError, match="ALLOW_ANONYMOUS_LEGACY_EXTRACT"):
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="x" * 40,
            session_cookie_secure=True,
            allow_anonymous_legacy_extract=True,
        )

    # dev_skip malware policy rejected in production
    with pytest.raises(ValidationError, match="MALWARE_SCAN_POLICY"):
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="x" * 40,
            session_cookie_secure=True,
            malware_scan_policy="dev_skip",
        )

    # Non-secure session cookie rejected in production
    with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE"):
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="x" * 40,
            session_cookie_secure=False,
        )


def test_external_ai_disabled_by_default_and_blocks_remote_hosts() -> None:
    with pytest.raises(ValidationError, match="ALLOW_EXTERNAL_AI"):
        Settings(_env_file=None, app_env="development", ai_provider="external_openai", allow_external_ai=False)

    with pytest.raises(ValidationError, match="non-local"):
        Settings(
            _env_file=None,
            app_env="development",
            ai_provider="ollama",
            ollama_base_url="https://remote-llm.example.com:11434",
            allow_external_ai=False,
        )

    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(_env_file=None, app_env="development", cors_origins="http://localhost:5173,*")


def test_alembic_postgres_offline_ddl_and_sqlite_cycle(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_bin = backend_dir / ".venv" / "bin" / "alembic"

    # 1. Offline PostgreSQL SQL generation
    pg_env = {**os.environ, "DATABASE_URL": "postgresql+psycopg://u:p@localhost:5432/db"}
    sql_proc = subprocess.run(
        [str(alembic_bin), "upgrade", "head", "--sql"],
        cwd=str(backend_dir),
        env=pg_env,
        capture_output=True,
        text=True,
        check=True,
    )
    ddl = sql_proc.stdout
    assert "CREATE EXTENSION IF NOT EXISTS vector" in ddl
    assert "CREATE INDEX ix_chunks_content_tsv ON document_chunks USING gin (content_tsv)" in ddl
    assert "CREATE INDEX ix_embeddings_hnsw_cosine ON embedding_records USING hnsw (embedding vector_cosine_ops)" in ddl
    for table in (
        "organizations",
        "departments",
        "roles",
        "groups",
        "users",
        "user_sessions",
        "documents",
        "document_versions",
        "document_access_policies",
        "ingestion_jobs",
        "document_chunks",
        "embedding_records",
        "audit_logs",
    ):
        assert f"CREATE TABLE {table}" in ddl

    # 2. Full upgrade -> downgrade -> upgrade cycle
    db_path = tmp_path / "alembic_cycle.db"
    sqlite_env = {**os.environ, "DATABASE_URL": f"sqlite+pysqlite:///{db_path}"}
    subprocess.run([str(alembic_bin), "upgrade", "head"], cwd=str(backend_dir), env=sqlite_env, check=True)
    subprocess.run([str(alembic_bin), "downgrade", "base"], cwd=str(backend_dir), env=sqlite_env, check=True)
    subprocess.run([str(alembic_bin), "upgrade", "head"], cwd=str(backend_dir), env=sqlite_env, check=True)


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Live PostgreSQL TEST_DATABASE_URL is not configured in this environment.",
)
def test_live_postgres_migrations_if_configured() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_bin = backend_dir / ".venv" / "bin" / "alembic"
    env = {**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]}
    subprocess.run([str(alembic_bin), "upgrade", "head"], cwd=str(backend_dir), env=env, check=True)
