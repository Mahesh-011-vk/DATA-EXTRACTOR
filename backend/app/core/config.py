from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_DEV_SECRET = "dev-only-insecure-secret-key-change-before-deploy-32"
_LOCAL_AI_HOSTS = {"localhost", "127.0.0.1", "::1", "ollama"}


def is_internal_ollama_host(host: str, *, allow_docker_internal: bool = False) -> bool:
    """Return True when Ollama runs locally or on private Railway internal networking."""
    normalized = host.strip().lower()
    if normalized in _LOCAL_AI_HOSTS or normalized.endswith(".railway.internal"):
        return True
    if allow_docker_internal and normalized == "host.docker.internal":
        return True
    return False


class Settings(BaseSettings):
    """Validated application configuration loaded from environment and .env files."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Data Extractor AI"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    api_v1_prefix: str = "/api/v1"

    # Security & sessions
    secret_key: str = _DEFAULT_DEV_SECRET
    session_cookie_name: str = "de_session"
    csrf_cookie_name: str = "de_csrf"
    session_ttl_minutes: int = Field(default=480, ge=5, le=43200)
    session_cookie_secure: bool = False
    session_cookie_samesite: Literal["lax", "strict"] = "lax"
    password_reset_ttl_minutes: int = Field(default=30, ge=5, le=120)
    min_password_length: int = Field(default=12, ge=8, le=128)
    login_rate_limit_max_attempts: int = Field(default=5, ge=1, le=100)
    login_rate_limit_window_seconds: int = Field(default=300, ge=10, le=3600)
    account_lockout_threshold: int = Field(default=5, ge=2, le=50)
    account_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    allow_anonymous_legacy_extract: bool = False
    allow_instant_workspace: bool = False
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trust_proxy_headers: bool = False

    # Database & Redis / Celery
    database_url: str = "postgresql+psycopg://data_extractor_app:change_me_local@127.0.0.1:5432/data_extractor"
    db_echo: bool = False
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_task_always_eager: bool = False
    serverless_sync_ingestion: bool = False

    # Storage
    storage_backend: Literal["local", "s3", "postgres"] = "local"
    local_storage_root: Path = Path("data/private_storage")
    upload_dir: Path = Path("data/uploads")
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_use_ssl: bool = True

    # Upload limits & quotas
    max_file_mb: int = Field(default=20, ge=1, le=200)
    max_pdf_pages: int = Field(default=200, ge=1, le=5000)
    max_image_pixels: int = Field(default=40_000_000, ge=100_000, le=200_000_000)
    max_archive_uncompressed_mb: int = Field(default=100, ge=1, le=1024)
    max_archive_files: int = Field(default=1000, ge=10, le=10000)
    max_archive_compression_ratio: int = Field(default=50, ge=2, le=200)
    extraction_timeout_seconds: int = Field(default=30, ge=5, le=300)
    default_org_quota_mb: int = Field(default=1024, ge=10, le=1_000_000)
    default_user_quota_mb: int = Field(default=256, ge=5, le=100_000)

    # Analytics (DuckDB constrained read-only engine)
    analyze_max_rows: int = Field(default=10_000, ge=1, le=100_000)
    analyze_max_cols: int = Field(default=100, ge=1, le=500)
    analyze_duckdb_timeout_seconds: float = Field(default=5.0, ge=0.5, le=30.0)
    analyze_duckdb_memory_limit: str = "128MB"
    analyze_duckdb_max_result_rows: int = Field(default=200, ge=1, le=1000)

    # Malware scanning
    malware_scan_policy: Literal[
        "quarantine_if_unavailable", "clamav", "dev_skip", "upload_guard_only"
    ] = "quarantine_if_unavailable"
    clamav_host: str = "127.0.0.1"
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    # AI providers (Decision 3: local-first Ollama, no silent external egress)
    ai_provider: Literal["ollama", "none", "external_openai"] = Field(
        default="ollama",
        validation_alias=AliasChoices("AI_PROVIDER", "LLM_PROVIDER"),
    )
    embedding_provider: Literal["ollama", "none", "external_openai"] = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_embedding_model: str = Field(
        default="bge-m3",
        validation_alias=AliasChoices("OLLAMA_EMBEDDING_MODEL", "EMBEDDING_MODEL"),
    )
    embedding_dimensions: int = Field(default=1024, ge=1, le=4096)
    ollama_chat_model: str = Field(
        default="qwen3.5:4b",
        validation_alias=AliasChoices("OLLAMA_CHAT_MODEL", "LLM_MODEL"),
    )
    ollama_chat_thinking: bool = False
    ollama_timeout_seconds: float = Field(default=90.0, ge=2.0, le=300.0)
    ollama_embed_batch_size: int = Field(default=16, ge=1, le=128)
    ollama_max_retries: int = Field(default=2, ge=0, le=5)
    allow_external_ai: bool = False
    external_ai_base_url: str | None = None
    external_ai_api_key: str | None = None
    external_embedding_model: str = "Qwen/Qwen3-Embedding-0.6B"
    external_chat_model: str = "qwen/qwen3-8b"
    neon_ai_gateway_base_url: str | None = None
    neon_ai_gateway_token: str | None = None

    # RAG Ingestion, Retrieval & Reranking
    rag_enabled: bool = True
    rag_top_k: int = Field(default=10, ge=1, le=100)
    rag_final_context_k: int = Field(default=5, ge=1, le=50)
    rag_min_semantic_similarity: float = Field(default=0.42, ge=0.0, le=1.0)
    rag_score_margin_drop: float = Field(default=0.14, ge=0.01, le=1.0)
    rag_chunk_size: int = Field(default=700, ge=100, le=2000)
    rag_chunk_overlap: int = Field(default=100, ge=0, le=500)
    rag_reranker_enabled: bool = False
    rag_reranker_model: str = "BAAI/bge-reranker-v2-m3"
    rag_rerank_candidate_k: int = Field(default=20, ge=1, le=100)
    rag_rerank_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    rag_chat_max_history_turns: int = Field(default=4, ge=0, le=12)

    @field_validator("analyze_duckdb_memory_limit")
    @classmethod
    def _validate_duckdb_mem(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"\d+(KB|MB|GB)", cleaned):
            raise ValueError("ANALYZE_DUCKDB_MEMORY_LIMIT must match <digits>(KB|MB|GB).")
        return cleaned

    @field_validator("cors_origins")
    @classmethod
    def _validate_cors(cls, value: str) -> str:
        origins = [item.strip() for item in value.split(",") if item.strip()]
        if any("*" in origin for origin in origins):
            raise ValueError("Wildcard CORS origins are prohibited; specify exact origins.")
        return ",".join(origins)

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        for env_key in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
            host = (os.getenv(env_key) or "").strip().removeprefix("https://").removeprefix("http://").strip("/")
            if host:
                origin = f"https://{host}"
                if origin not in origins:
                    origins.append(origin)
        return origins

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024

    @property
    def is_production_like(self) -> bool:
        return self.app_env in {"staging", "production"}

    @property
    def active_embedding_model(self) -> str:
        if self.embedding_provider == "external_openai":
            return self.external_embedding_model
        return self.ollama_embedding_model

    @property
    def active_chat_model(self) -> str:
        if self.ai_provider == "external_openai":
            return self.external_chat_model
        return self.ollama_chat_model

    @model_validator(mode="after")
    def _enforce_security_invariants(self) -> "Settings":
        if self.is_production_like:
            if self.secret_key == _DEFAULT_DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be at least 32 characters and non-default in staging/production.")
            if self.allow_anonymous_legacy_extract:
                raise ValueError("ALLOW_ANONYMOUS_LEGACY_EXTRACT cannot be enabled in staging/production.")
            if self.malware_scan_policy == "dev_skip":
                raise ValueError("MALWARE_SCAN_POLICY=dev_skip is prohibited in staging/production.")
            if not self.session_cookie_secure:
                raise ValueError("SESSION_COOKIE_SECURE must be true in staging/production.")

        if (
            self.ai_provider == "external_openai" or self.embedding_provider == "external_openai"
        ) and not self.allow_external_ai:
            raise ValueError("External AI provider selected while ALLOW_EXTERNAL_AI=false.")

        if self.external_ai_base_url and "generativelanguage.googleapis.com" in self.external_ai_base_url.lower():
            if "external_embedding_model" not in self.model_fields_set:
                self.external_embedding_model = "gemini-embedding-001"
            if "external_chat_model" not in self.model_fields_set:
                self.external_chat_model = "gemini-2.5-flash"

        if self.ai_provider == "ollama" and not self.allow_external_ai:
            parsed = urlparse(self.ollama_base_url)
            host = (parsed.hostname or "").lower()
            if not is_internal_ollama_host(host, allow_docker_internal=not self.is_production_like):
                raise ValueError(
                    f"OLLAMA_BASE_URL host '{host}' is non-local while ALLOW_EXTERNAL_AI=false."
                )

        if self.rag_chunk_overlap >= self.rag_chunk_size:
            raise ValueError("RAG_CHUNK_OVERLAP must be strictly less than RAG_CHUNK_SIZE.")

        if self.rag_final_context_k > self.rag_top_k:
            raise ValueError("RAG_FINAL_CONTEXT_K cannot exceed RAG_TOP_K.")

        if self.rag_enabled and self.embedding_dimensions != 1024:
            raise ValueError(
                "EMBEDDING_DIMENSIONS must be 1024 to match embedding_records.embedding VECTOR(1024)."
            )

        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3.")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated application settings."""
    return Settings()
