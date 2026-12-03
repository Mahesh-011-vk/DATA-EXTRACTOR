from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import defusedxml.ElementTree as DefusedET
import filetype
import pymupdf
from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings
from app.core.exceptions import ValidationRejectedError

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".txt",
    ".csv",
    ".xlsx",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".tif",
    ".tiff",
}

EXPECTED_MIMES: dict[str, set[str]] = {
    ".pdf": {"application/pdf"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    ".txt": {"text/plain"},
    ".csv": {"text/csv", "application/csv", "text/plain"},
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".webp": {"image/webp"},
    ".tif": {"image/tiff"},
    ".tiff": {"image/tiff"},
}

GENERIC_MIMES = {"", "application/octet-stream"}

_BINARY_MAGIC_PREFIXES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\x7fELF",
    b"MZ",
    b"\xca\xfe\xba\xbe",
    b"\xcf\xfa\xed\xfe",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
)


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    original_filename: str
    safe_filename: str
    ext: str
    declared_mime: str | None
    detected_mime: str
    size_bytes: int
    sha256_hash: str
    raw_bytes: bytes
    page_count: int | None = None


def validate_and_sanitize_filename(raw_name: str | None) -> tuple[str, str, str]:
    """Reject path traversal or control bytes; return (original_basename, safe_name, ext)."""
    if not raw_name or not raw_name.strip():
        raise ValidationRejectedError("Filename is required.", code="invalid_filename", status_code=400)
    if "\x00" in raw_name or any(ord(ch) < 32 for ch in raw_name):
        raise ValidationRejectedError("Filename contains invalid control characters.", code="invalid_filename", status_code=400)
    if ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        raise ValidationRejectedError("Filename must not contain path separators or traversal segments.", code="path_traversal_rejected", status_code=400)

    # Extra defense against platform-specific path splitting
    posix_name = PurePosixPath(raw_name).name
    win_name = PureWindowsPath(posix_name).name
    if win_name != raw_name or win_name in {".", ".."}:
        raise ValidationRejectedError("Invalid filename.", code="invalid_filename", status_code=400)

    ext = Path(win_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationRejectedError(
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            code="unsupported_file_type",
            status_code=415,
        )
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", win_name)[:120]
    return win_name, safe_name, ext


async def read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Stream upload in chunks with strict max-byte enforcement."""
    buf = bytearray()
    chunk_size = 64 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        if len(buf) + len(chunk) > max_bytes:
            raise ValidationRejectedError(
                f"File exceeds the {max_bytes // (1024 * 1024)} MB limit.",
                code="file_too_large",
                status_code=413,
            )
        buf.extend(chunk)
    if not buf:
        raise ValidationRejectedError("The uploaded file is empty.", code="empty_file", status_code=400)
    return bytes(buf)


def _check_declared_mime(ext: str, declared_mime: str | None) -> None:
    if not declared_mime:
        return
    normalized = declared_mime.split(";")[0].strip().lower()
    if normalized in GENERIC_MIMES:
        return
    if normalized not in EXPECTED_MIMES[ext]:
        raise ValidationRejectedError(
            f"Declared MIME type '{normalized}' does not match '{ext}'.",
            code="mime_mismatch",
            status_code=415,
        )


def _validate_zip_ooxml(raw: bytes, ext: str, settings: Settings) -> None:
    if not raw.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise ValidationRejectedError(f"File signature is not a valid {ext.upper()} archive.", code="invalid_signature", status_code=415)

    required_member = "word/document.xml" if ext == ".docx" else "xl/workbook.xml"
    max_uncompressed = settings.max_archive_uncompressed_mb * 1024 * 1024
    compressed_len = max(len(raw), 1)
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            infos = zf.infolist()
            if len(infos) > settings.max_archive_files:
                raise ValidationRejectedError("Archive contains too many internal entries.", code="archive_limit_exceeded", status_code=422)

            names = set()
            total_uncompressed = 0
            for info in infos:
                member = info.filename
                if member.startswith("/") or ".." in PurePosixPath(member).parts or "\\" in member:
                    raise ValidationRejectedError("Unsafe archive member path detected.", code="unsafe_archive_entry", status_code=422)
                total_uncompressed += max(info.file_size, 0)
                if total_uncompressed > max_uncompressed:
                    raise ValidationRejectedError("Archive uncompressed size exceeds security limit.", code="archive_bomb_rejected", status_code=422)
                names.add(member)

            if total_uncompressed / compressed_len > settings.max_archive_compression_ratio and total_uncompressed > 5 * 1024 * 1024:
                raise ValidationRejectedError("Archive compression ratio exceeds security threshold.", code="archive_bomb_rejected", status_code=422)

            if required_member not in names:
                raise ValidationRejectedError(f"Missing required {ext.upper()} structure ({required_member}).", code="invalid_structure", status_code=422)

            # Inspect XML members using actual decompressed bytes so spoofed headers cannot bypass limits.
            actual_decompressed = 0
            for info in infos:
                if info.is_dir():
                    continue
                with zf.open(info, "r") as member_stream:
                    member_buf = bytearray()
                    while True:
                        chunk = member_stream.read(64 * 1024)
                        if not chunk:
                            break
                        actual_decompressed += len(chunk)
                        if actual_decompressed > max_uncompressed:
                            raise ValidationRejectedError("Decompressed archive size exceeds security limit.", code="archive_bomb_rejected", status_code=422)
                        if actual_decompressed / compressed_len > settings.max_archive_compression_ratio and actual_decompressed > 5 * 1024 * 1024:
                            raise ValidationRejectedError("Archive compression ratio exceeds security threshold.", code="archive_bomb_rejected", status_code=422)
                        if info.filename.lower().endswith((".xml", ".rels")):
                            member_buf.extend(chunk)
                if info.filename.lower().endswith((".xml", ".rels")) and member_buf:
                    DefusedET.fromstring(bytes(member_buf))
    except ValidationRejectedError:
        raise
    except (zipfile.BadZipFile, DefusedET.EntitiesForbidden, DefusedET.ExternalReferenceForbidden, DefusedET.DTDForbidden, Exception) as exc:
        raise ValidationRejectedError(
            f"Malformed or unsafe {ext.upper()} document ({exc.__class__.__name__}).",
            code="invalid_structure",
            status_code=422,
        ) from exc


def _validate_pdf(raw: bytes, settings: Settings) -> int:
    if not raw.lstrip().startswith(b"%PDF-"):
        raise ValidationRejectedError("File signature does not match PDF.", code="invalid_signature", status_code=415)
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ValidationRejectedError("Encrypted or password-protected PDFs are not supported.", code="encrypted_pdf", status_code=422)
            page_count = int(pdf.page_count)
            if page_count <= 0:
                raise ValidationRejectedError("PDF contains zero pages.", code="invalid_pdf", status_code=422)
            if page_count > settings.max_pdf_pages:
                raise ValidationRejectedError(
                    f"PDF page count ({page_count}) exceeds limit ({settings.max_pdf_pages}).",
                    code="pdf_page_limit_exceeded",
                    status_code=422,
                )
            return page_count
    except ValidationRejectedError:
        raise
    except Exception as exc:
        raise ValidationRejectedError(f"Invalid or corrupted PDF ({exc.__class__.__name__}).", code="invalid_pdf", status_code=422) from exc


def _validate_image(raw: bytes, ext: str, settings: Settings) -> str:
    kind = filetype.guess(raw)
    expected = EXPECTED_MIMES[ext]
    if kind is None or kind.mime not in expected:
        raise ValidationRejectedError(
            f"File signature does not match expected image format ({ext}).",
            code="invalid_signature",
            status_code=415,
        )
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with Image.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width <= 0 or height <= 0 or (width * height) > settings.max_image_pixels:
                raise ValidationRejectedError("Image dimensions exceed allowed pixel limit.", code="image_dimension_exceeded", status_code=422)
            img.verify()
        return kind.mime
    except ValidationRejectedError:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise ValidationRejectedError(
            f"Invalid or oversized image ({exc.__class__.__name__}).",
            code="invalid_image",
            status_code=422,
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def _validate_text(raw: bytes, ext: str) -> str:
    if b"\x00" in raw:
        raise ValidationRejectedError("Binary NUL bytes are not allowed in text or CSV files.", code="invalid_signature", status_code=415)
    if any(raw.startswith(prefix) for prefix in _BINARY_MAGIC_PREFIXES):
        raise ValidationRejectedError("Binary signature detected inside text/CSV upload.", code="invalid_signature", status_code=415)
    kind = filetype.guess(raw)
    if kind is not None:
        raise ValidationRejectedError(f"Detected binary content ({kind.mime}) inside {ext} upload.", code="invalid_signature", status_code=415)
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationRejectedError("Text/CSV upload must be valid UTF-8 encoded text.", code="invalid_encoding", status_code=422) from exc
    return "text/csv" if ext == ".csv" else "text/plain"


def validate_upload_bytes(
    raw: bytes,
    filename: str | None,
    declared_mime: str | None,
    settings: Settings,
) -> ValidatedUpload:
    """Perform full signature, MIME, archive/PDF/image bomb, and filename checks."""
    original_name, safe_name, ext = validate_and_sanitize_filename(filename)
    if not raw:
        raise ValidationRejectedError("The uploaded file is empty.", code="empty_file", status_code=400)
    if len(raw) > settings.max_file_bytes:
        raise ValidationRejectedError(
            f"File exceeds the {settings.max_file_mb} MB limit.",
            code="file_too_large",
            status_code=413,
        )
    _check_declared_mime(ext, declared_mime)

    page_count: int | None = None
    if ext == ".pdf":
        page_count = _validate_pdf(raw, settings)
        detected_mime = "application/pdf"
    elif ext in {".docx", ".xlsx"}:
        _validate_zip_ooxml(raw, ext, settings)
        detected_mime = next(iter(EXPECTED_MIMES[ext]))
    elif ext in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
        detected_mime = _validate_image(raw, ext, settings)
    else:
        detected_mime = _validate_text(raw, ext)

    sha256_hash = hashlib.sha256(raw).hexdigest()
    return ValidatedUpload(
        original_filename=original_name,
        safe_filename=safe_name,
        ext=ext,
        declared_mime=declared_mime,
        detected_mime=detected_mime,
        size_bytes=len(raw),
        sha256_hash=sha256_hash,
        raw_bytes=raw,
        page_count=page_count,
    )


async def validate_upload_file(upload: UploadFile, settings: Settings) -> ValidatedUpload:
    """Validate UploadFile metadata, stream size limit, and binary structure."""
    validate_and_sanitize_filename(upload.filename)
    raw = await read_upload_bounded(upload, settings.max_file_bytes)
    return validate_upload_bytes(raw, upload.filename, upload.content_type, settings)
