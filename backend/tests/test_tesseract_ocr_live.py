from __future__ import annotations

import io
import shutil
from pathlib import Path

import pymupdf
import pytest
import pytesseract
from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings
from app.services.extraction import extract_text_from_bytes


def _render_crisp_text_png(text: str) -> bytes:
    """Render high-contrast text PNG legible to Tesseract OCR without external fonts."""
    small = Image.new("RGB", (320, 48), "white")
    draw = ImageDraw.Draw(small)
    font = ImageFont.load_default()
    draw.text((8, 12), text, fill="black", font=font)
    # Upscale cleanly 4x with NEAREST/BICUBIC so Tesseract 5 reads glyphs accurately.
    large = small.resize((1280, 192), Image.Resampling.BICUBIC)
    buf = io.BytesIO()
    large.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract binary not installed on PATH.")
def test_tesseract_discovery_version_png_scanned_pdf_timeout_failure_and_cleanup(tmp_path: Path) -> None:
    exe = shutil.which("tesseract")
    assert exe is not None
    version = pytesseract.get_tesseract_version()
    assert int(version.major) >= 4

    upload_dir = tmp_path / "ocr_tmp"
    settings = Settings(
        _env_file=None,
        app_env="test",
        upload_dir=upload_dir,
        local_storage_root=tmp_path / "storage",
        extraction_timeout_seconds=15,
    )

    # 1. Synthetic PNG OCR via extract_text_from_bytes
    png_bytes = _render_crisp_text_png("CONFIDENTIAL CONTRACT 2026")
    text, method, pages = extract_text_from_bytes(png_bytes, ".png", settings)
    assert method == "Tesseract OCR"
    assert pages == 1
    assert "CONTRACT" in text.upper()
    assert list(upload_dir.iterdir()) == []

    # 2. Synthetic scanned PDF (image-only page, zero text layer) -> Tesseract OCR fallback
    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page(width=640, height=200)
    page.insert_image(pymupdf.Rect(20, 20, 620, 180), stream=png_bytes)
    scanned_pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    pdf_text, pdf_method, pdf_pages = extract_text_from_bytes(scanned_pdf_bytes, ".pdf", settings)
    assert pdf_method == "Tesseract OCR (scanned PDF)"
    assert pdf_pages == 1
    assert "CONTRACT" in pdf_text.upper()
    assert list(upload_dir.iterdir()) == []

    # 3. OCR timeout verification
    with Image.open(io.BytesIO(png_bytes)) as img:
        with pytest.raises(RuntimeError, match="Tesseract process timeout"):
            pytesseract.image_to_string(img, timeout=0.0001)

    # 4. OCR failure handling + temp cleanup on corrupt PNG bytes
    with pytest.raises(Exception):
        extract_text_from_bytes(b"\x89PNG\r\n\x1a\ncorrupt_payload", ".png", settings)
    assert list(upload_dir.iterdir()) == []
