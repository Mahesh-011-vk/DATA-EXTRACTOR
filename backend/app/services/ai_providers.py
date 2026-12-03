from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import Settings, is_internal_ollama_host
from app.core.exceptions import AppError, ProviderNotConfiguredError, ValidationRejectedError
from app.core.logging import get_logger

logger = get_logger(__name__)


def _ensure_local_ollama_allowed(base_url: str, settings: Settings) -> None:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if not settings.allow_external_ai and not is_internal_ollama_host(
        host,
        allow_docker_internal=not settings.is_production_like,
    ):
        raise ProviderNotConfiguredError(
            "Remote AI endpoint blocked while ALLOW_EXTERNAL_AI=false."
        )


def _is_loopback_url(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _build_ollama_client(settings: Settings) -> httpx.Client:
    """Create httpx client bypassing proxy env vars for local Ollama URLs."""
    _ensure_local_ollama_allowed(settings.ollama_base_url, settings)
    return httpx.Client(
        base_url=settings.ollama_base_url.rstrip("/"),
        timeout=settings.ollama_timeout_seconds,
        trust_env=not _is_loopback_url(settings.ollama_base_url),
    )


@dataclass(frozen=True, slots=True)
class EmbeddingBatchResult:
    vectors: list[list[float]]
    model: str
    dimensions: int
    latency_ms: float


@dataclass(frozen=True, slots=True)
class ChatCompletionResult:
    content: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: float


class EmbeddingProvider(ABC):
    """Abstract embedding provider producing verified fixed-dimension dense vectors."""

    model_name: str
    model_version: str
    dimensions: int

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> EmbeddingBatchResult:
        raise NotImplementedError


class LLMProvider(ABC):
    """Abstract local/approved chat completion provider."""

    model_name: str

    @abstractmethod
    def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float = 0.1,
    ) -> ChatCompletionResult:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    chunk_id: str
    text: str
    initial_score: float


@dataclass(frozen=True, slots=True)
class RerankResult:
    scores_by_chunk_id: dict[str, float]
    active: bool
    provider: str
    latency_ms: float
    reason: str | None = None


class RerankerProvider(ABC):
    """Replaceable candidate reranking interface."""

    @abstractmethod
    def status(self) -> dict[str, object]:
        raise NotImplementedError

    @abstractmethod
    def rerank(
        self,
        query: str,
        candidates: list[RerankCandidate],
        *,
        top_k: int,
    ) -> RerankResult:
        raise NotImplementedError


class NoOpRerankerProvider(RerankerProvider):
    """Baseline hybrid-RRF passthrough reported honestly when local cross-encoder is inactive."""

    def __init__(self, reason: str = "reranker_disabled") -> None:
        self._reason = reason

    def status(self) -> dict[str, object]:
        return {"active": False, "provider": "hybrid_rrf_baseline", "reason": self._reason}

    def rerank(
        self,
        query: str,
        candidates: list[RerankCandidate],
        *,
        top_k: int,
    ) -> RerankResult:
        del query, top_k
        return RerankResult(
            scores_by_chunk_id={c.chunk_id: c.initial_score for c in candidates},
            active=False,
            provider="hybrid_rrf_baseline",
            latency_ms=0.0,
            reason=self._reason,
        )


class CrossEncoderRerankerProvider(RerankerProvider):
    """Optional local cross-encoder reranker with bounded runtime and fail-open to RRF baseline."""

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.rag_reranker_model
        self.timeout_seconds = settings.rag_rerank_timeout_seconds
        self._encoder: Any = None
        self._init_error: str | None = None
        try:
            from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]

            self._encoder = CrossEncoder(self.model_name)
        except Exception as exc:
            self._init_error = f"local_reranker_unavailable:{exc.__class__.__name__}"

    def status(self) -> dict[str, object]:
        if self._encoder is None:
            return {
                "active": False,
                "provider": "cross_encoder",
                "model": self.model_name,
                "reason": self._init_error or "model_not_loaded",
            }
        return {"active": True, "provider": "cross_encoder", "model": self.model_name}

    def rerank(
        self,
        query: str,
        candidates: list[RerankCandidate],
        *,
        top_k: int,
    ) -> RerankResult:
        if not candidates:
            return RerankResult(scores_by_chunk_id={}, active=False, provider="cross_encoder", latency_ms=0.0)
        if self._encoder is None:
            return RerankResult(
                scores_by_chunk_id={c.chunk_id: c.initial_score for c in candidates},
                active=False,
                provider="hybrid_rrf_baseline",
                latency_ms=0.0,
                reason=self._init_error or "local_reranker_unavailable",
            )
        t0 = time.perf_counter()
        try:
            pairs = [(query, c.text) for c in candidates]
            raw_scores = self._encoder.predict(pairs)
            elapsed = (time.perf_counter() - t0) * 1000.0
            if elapsed > self.timeout_seconds * 1000.0:
                logger.warning("reranker_timeout_exceeded", latency_ms=round(elapsed, 2))
            scored = {c.chunk_id: float(score) for c, score in zip(candidates, raw_scores, strict=True)}
            del top_k
            return RerankResult(
                scores_by_chunk_id=scored,
                active=True,
                provider=self.model_name,
                latency_ms=round(elapsed, 2),
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return RerankResult(
                scores_by_chunk_id={c.chunk_id: c.initial_score for c in candidates},
                active=False,
                provider="hybrid_rrf_baseline",
                latency_ms=round(elapsed, 2),
                reason=f"rerank_failed:{exc.__class__.__name__}",
            )


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Local Ollama /api/embed client with batching, retries, and strict dimension check."""

    def __init__(self, settings: Settings) -> None:
        if settings.embedding_provider != "ollama":
            raise ProviderNotConfiguredError("Embedding provider is disabled in configuration.")
        self.settings = settings
        self.model_name = settings.ollama_embedding_model
        self.model_version = "v1"
        self.dimensions = settings.embedding_dimensions

    def embed_texts(self, texts: list[str]) -> EmbeddingBatchResult:
        if not texts:
            return EmbeddingBatchResult(vectors=[], model=self.model_name, dimensions=self.dimensions, latency_ms=0.0)

        t0 = time.perf_counter()
        all_vectors: list[list[float]] = []
        batch_size = self.settings.ollama_embed_batch_size

        with _build_ollama_client(self.settings) as client:
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                payload = self._post_with_retry(client, "/api/embed", {"model": self.model_name, "input": batch})
                embeddings = payload.get("embeddings")
                if not isinstance(embeddings, list) or len(embeddings) != len(batch):
                    raise AppError(
                        "embedding_invalid_response",
                        "Embedding provider returned an unexpected payload size.",
                        status_code=502,
                    )
                for vec in embeddings:
                    if not isinstance(vec, list) or len(vec) != self.dimensions:
                        actual = len(vec) if isinstance(vec, list) else -1
                        raise ValidationRejectedError(
                            f"Embedding dimension mismatch: expected {self.dimensions}, got {actual}.",
                            code="embedding_dimension_mismatch",
                            status_code=422,
                        )
                    all_vectors.append([float(x) for x in vec])

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return EmbeddingBatchResult(
            vectors=all_vectors,
            model=self.model_name,
            dimensions=self.dimensions,
            latency_ms=elapsed,
        )

    def _post_with_retry(self, client: httpx.Client, path: str, body: dict[str, Any]) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(self.settings.ollama_max_retries + 1):
            try:
                resp = client.post(path, json=body)
                if resp.status_code == 404:
                    raise ProviderNotConfiguredError(
                        f"Ollama model '{self.model_name}' is not installed locally. Install with: ollama pull {self.model_name}"
                    )
                if resp.status_code >= 500:
                    raise httpx.HTTPStatusError("Ollama server error", request=resp.request, response=resp)
                resp.raise_for_status()
                return resp.json()  # type: ignore[no-any-return]
            except ProviderNotConfiguredError:
                raise
            except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < self.settings.ollama_max_retries:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise ProviderNotConfiguredError(
                    f"Local Ollama embedding service unavailable ({exc.__class__.__name__})."
                ) from exc
        raise ProviderNotConfiguredError(
            f"Local Ollama embedding service unavailable ({last_exc.__class__.__name__ if last_exc else 'error'})."
        )


class OllamaChatProvider(LLMProvider):
    """Local Ollama /api/chat client enforcing non-external policy and structured validation."""

    def __init__(self, settings: Settings) -> None:
        if settings.ai_provider != "ollama":
            raise ProviderNotConfiguredError(
                "Local Ollama chat provider is not active; external or disabled provider refused."
            )
        self.settings = settings
        self.model_name = settings.ollama_chat_model

    def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float = 0.1,
    ) -> ChatCompletionResult:
        t0 = time.perf_counter()
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "stream": False,
            "think": self.settings.ollama_chat_thinking,
            "options": {"temperature": temperature},
        }
        if json_mode:
            payload["format"] = "json"

        with _build_ollama_client(self.settings) as client:
            last_exc: Exception | None = None
            for attempt in range(self.settings.ollama_max_retries + 1):
                try:
                    resp = client.post("/api/chat", json=payload)
                    if resp.status_code == 404:
                        raise ProviderNotConfiguredError(
                            f"Ollama chat model '{self.model_name}' is not installed locally. Install with: ollama pull {self.model_name}"
                        )
                    if resp.status_code >= 500:
                        raise httpx.HTTPStatusError("Ollama server error", request=resp.request, response=resp)
                    resp.raise_for_status()
                    data = resp.json()
                    msg = data.get("message") or {}
                    content = str(msg.get("content") or "").strip()
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                    return ChatCompletionResult(
                        content=content,
                        model=str(data.get("model") or self.model_name),
                        prompt_tokens=data.get("prompt_eval_count"),
                        completion_tokens=data.get("eval_count"),
                        latency_ms=elapsed,
                    )
                except ProviderNotConfiguredError:
                    raise
                except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError) as exc:
                    last_exc = exc
                    if attempt < self.settings.ollama_max_retries:
                        time.sleep(0.25 * (attempt + 1))
                        continue
                    raise ProviderNotConfiguredError(
                        f"Local Ollama chat service unavailable ({exc.__class__.__name__})."
                    ) from exc
            raise ProviderNotConfiguredError(
                f"Local Ollama chat service unavailable ({last_exc.__class__.__name__ if last_exc else 'error'})."
            )


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    return OllamaEmbeddingProvider(settings)


def get_llm_provider(settings: Settings) -> LLMProvider:
    return OllamaChatProvider(settings)


def get_reranker_provider(settings: Settings) -> RerankerProvider:
    if not settings.rag_reranker_enabled:
        return NoOpRerankerProvider(reason="RAG_RERANKER_ENABLED=false")
    return CrossEncoderRerankerProvider(settings)


def _model_installed(installed_names: set[str], expected: str) -> bool:
    if expected in installed_names:
        return True
    if ":" not in expected and f"{expected}:latest" in installed_names:
        return True
    return False


def check_ollama_health(settings: Settings) -> dict[str, object]:
    """Probe local Ollama /api/tags without downloading models or leaking host credentials."""
    if settings.ai_provider != "ollama":
        return {"status": "disabled", "provider": settings.ai_provider}
    try:
        with httpx.Client(
            base_url=settings.ollama_base_url.rstrip("/"),
            timeout=2.0,
            trust_env=not _is_loopback_url(settings.ollama_base_url),
        ) as client:
            resp = client.get("/api/tags")
            resp.raise_for_status()
            models = {
                str(item.get("name") or "")
                for item in (resp.json().get("models") or [])
                if isinstance(item, dict)
            }
        emb_ready = _model_installed(models, settings.ollama_embedding_model)
        chat_ready = _model_installed(models, settings.ollama_chat_model)
        return {
            "status": "ok" if (emb_ready and chat_ready) else "missing_models",
            "embedding_model": settings.ollama_embedding_model,
            "embedding_model_installed": emb_ready,
            "chat_model": settings.ollama_chat_model,
            "chat_model_installed": chat_ready,
            "installed_models": sorted(m for m in models if m),
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "detail": exc.__class__.__name__,
            "embedding_model": settings.ollama_embedding_model,
            "chat_model": settings.ollama_chat_model,
        }
