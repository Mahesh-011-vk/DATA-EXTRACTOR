from __future__ import annotations

import os
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:  # pragma: no cover - optional in serverless builds without S3
    boto3 = None  # type: ignore[assignment]
    BotoCoreError = ClientError = Exception  # type: ignore[misc,assignment]

from sqlalchemy import text

from app.core.config import Settings
from app.core.exceptions import AppError, ValidationRejectedError


def build_storage_key(org_id: uuid.UUID, doc_id: uuid.UUID, version_id: uuid.UUID) -> str:
    """Create a randomized private storage key free of client-supplied filenames."""
    return f"{org_id}/{doc_id}/{version_id}/{uuid.uuid4().hex}.bin"


def validate_storage_key(storage_key: str) -> str:
    if not storage_key or "\x00" in storage_key or storage_key.startswith("/") or "\\" in storage_key:
        raise ValidationRejectedError("Invalid storage key.", code="invalid_storage_key", status_code=400)
    parts = storage_key.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValidationRejectedError("Path traversal detected in storage key.", code="invalid_storage_key", status_code=400)
    return storage_key


class StorageBackend(ABC):
    """Abstract private file storage adapter."""

    backend_name: str

    @abstractmethod
    def put_bytes(self, storage_key: str, data: bytes) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_bytes(self, storage_key: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def delete(self, storage_key: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def exists(self, storage_key: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def health_check(self) -> dict[str, object]:
        raise NotImplementedError


class LocalPrivateStorage(StorageBackend):
    """Private filesystem storage kept outside public web directories."""

    backend_name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass

    def _resolve_path(self, storage_key: str) -> Path:
        validate_storage_key(storage_key)
        candidate = (self.root / storage_key).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValidationRejectedError("Storage path escapes private root.", code="invalid_storage_key", status_code=400)
        return candidate

    def put_bytes(self, storage_key: str, data: bytes) -> None:
        target = self._resolve_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_path = target.with_name(f".tmp_{uuid.uuid4().hex}")
        try:
            temp_path.write_bytes(data)
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)

    def get_bytes(self, storage_key: str) -> bytes:
        target = self._resolve_path(storage_key)
        if not target.is_file():
            raise AppError("storage_object_missing", "Stored document file could not be located.", status_code=404)
        return target.read_bytes()

    def delete(self, storage_key: str) -> None:
        target = self._resolve_path(storage_key)
        target.unlink(missing_ok=True)
        # Clean up empty leaf directories inside private storage root without touching root itself.
        parent = target.parent
        while parent != self.root and parent.is_relative_to(self.root):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def exists(self, storage_key: str) -> bool:
        target = self._resolve_path(storage_key)
        return target.is_file()

    def health_check(self) -> dict[str, object]:
        probe = self.root / f".health_{uuid.uuid4().hex}"
        try:
            probe.write_bytes(b"ok")
            probe.unlink(missing_ok=True)
            return {"status": "ok", "backend": self.backend_name}
        except OSError as exc:
            return {"status": "error", "backend": self.backend_name, "detail": exc.__class__.__name__}


class S3CompatibleStorage(StorageBackend):
    """S3-compatible object storage adapter for production deployments."""

    backend_name = "s3"

    def __init__(
        self,
        bucket: str,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        use_ssl: bool = True,
    ) -> None:
        if boto3 is None:
            raise RuntimeError("boto3 is required when STORAGE_BACKEND=s3.")
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
            use_ssl=use_ssl,
        )

    def put_bytes(self, storage_key: str, data: bytes) -> None:
        validate_storage_key(storage_key)
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=storage_key,
                Body=data,
                ServerSideEncryption="AES256",
            )
        except (BotoCoreError, ClientError) as exc:
            raise AppError("storage_write_failed", f"Object storage write failed ({exc.__class__.__name__}).", 503) from exc

    def get_bytes(self, storage_key: str) -> bytes:
        validate_storage_key(storage_key)
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=storage_key)
            return bytes(resp["Body"].read())
        except (BotoCoreError, ClientError) as exc:
            raise AppError("storage_read_failed", f"Object storage read failed ({exc.__class__.__name__}).", 503) from exc

    def delete(self, storage_key: str) -> None:
        validate_storage_key(storage_key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=storage_key)
        except (BotoCoreError, ClientError) as exc:
            raise AppError("storage_delete_failed", f"Object storage delete failed ({exc.__class__.__name__}).", 503) from exc

    def exists(self, storage_key: str) -> bool:
        validate_storage_key(storage_key)
        try:
            self.client.head_object(Bucket=self.bucket, Key=storage_key)
            return True
        except ClientError:
            return False

    def health_check(self) -> dict[str, object]:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return {"status": "ok", "backend": self.backend_name}
        except (BotoCoreError, ClientError) as exc:
            return {"status": "error", "backend": self.backend_name, "detail": exc.__class__.__name__}


class PostgresBlobStorage(StorageBackend):
    """Stores document bytes directly inside PostgreSQL for single-app serverless deploys."""

    backend_name = "postgres"

    def __init__(self, settings: Settings) -> None:
        from app.db.session import get_session_factory

        self._session_factory = get_session_factory(settings)

    def put_bytes(self, storage_key: str, data: bytes) -> None:
        from app.models.document import StoredBlob

        validate_storage_key(storage_key)
        with self._session_factory() as db:
            existing = db.get(StoredBlob, storage_key)
            if existing is None:
                db.add(StoredBlob(storage_key=storage_key, content_bytes=data, size_bytes=len(data)))
            else:
                existing.content_bytes = data
                existing.size_bytes = len(data)
            db.commit()

    def get_bytes(self, storage_key: str) -> bytes:
        from app.models.document import StoredBlob

        validate_storage_key(storage_key)
        with self._session_factory() as db:
            row = db.get(StoredBlob, storage_key)
            if row is None:
                raise AppError("storage_object_missing", "Stored document file could not be located.", status_code=404)
            return bytes(row.content_bytes)

    def delete(self, storage_key: str) -> None:
        from app.models.document import StoredBlob

        validate_storage_key(storage_key)
        with self._session_factory() as db:
            row = db.get(StoredBlob, storage_key)
            if row is not None:
                db.delete(row)
                db.commit()

    def exists(self, storage_key: str) -> bool:
        from app.models.document import StoredBlob

        validate_storage_key(storage_key)
        with self._session_factory() as db:
            return db.get(StoredBlob, storage_key) is not None

    def health_check(self) -> dict[str, object]:
        try:
            with self._session_factory() as db:
                db.execute(text("SELECT 1"))
            return {"status": "ok", "backend": self.backend_name}
        except Exception as exc:
            return {"status": "error", "backend": self.backend_name, "detail": exc.__class__.__name__}


def get_storage_backend(settings: Settings) -> StorageBackend:
    if settings.storage_backend == "s3":
        return S3CompatibleStorage(
            bucket=settings.s3_bucket or "",
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            use_ssl=settings.s3_use_ssl,
        )
    if settings.storage_backend == "postgres":
        return PostgresBlobStorage(settings)
    return LocalPrivateStorage(settings.local_storage_root)
