from __future__ import annotations

import csv
import io
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from PIL import Image

try:
    import pytesseract
except ImportError:  # pragma: no cover - optional when OCR omitted in serverless deploys
    pytesseract = None  # type: ignore[assignment]

from app.core.config import Settings
from app.core.exceptions import ValidationRejectedError

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_NUM_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+){0,3}|SECTION\s+\d+|ARTICLE\s+[IVX\d]+)[.):]?\s+\S.{2,80}$", re.I)


@dataclass(frozen=True, slots=True)
class StructuredSegment:
    content: str
    element_type: str  # heading | paragraph | table | ocr_page | spreadsheet_rows
    page_start: int | None = None
    page_end: int | None = None
    section_path: str | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    table_headers: list[str] | None = None
    char_start: int | None = None
    char_end: int | None = None


@dataclass(frozen=True, slots=True)
class ExtractedDocumentResult:
    text: str
    method: str
    page_count: int | None
    segments: list[StructuredSegment]


def neutralize_csv_cell(value: Any) -> str:
    """Protect exported CSV cells from spreadsheet formula injection."""
    text = "" if value is None else str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _looks_like_heading(line: str) -> tuple[bool, str]:
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return False, stripped
    md_match = _MD_HEADING_RE.match(stripped)
    if md_match:
        return True, md_match.group(2).strip()
    if _NUM_HEADING_RE.match(stripped) and not stripped.endswith("."):
        return True, stripped.rstrip(":")
    letters = len(re.findall(r"[A-Za-z]", stripped))
    if letters >= 3 and len(stripped) <= 70:
        if stripped == stripped.upper() and (letters / len(stripped)) >= 0.5:
            return True, stripped.rstrip(":")
        if stripped.endswith(":") and len(stripped.split()) <= 7:
            return True, stripped.rstrip(":")
    return False, stripped


def _rows_to_markdown_table(rows: list[list[str]]) -> tuple[str, list[str]]:
    clean_rows = [[re.sub(r"\s+", " ", cell or "").replace("|", "/").strip() for cell in row] for row in rows]
    clean_rows = [r for r in clean_rows if any(c for c in r)]
    if not clean_rows:
        return "", []
    width = max(len(r) for r in clean_rows)
    padded = [r + [""] * (width - len(r)) for r in clean_rows]
    headers = padded[0]
    sep = ["---"] * width
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for row in padded[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines), headers


def _decode_csv_rows(raw_bytes: bytes) -> list[list[str]]:
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("latin-1", errors="replace")
    return list(csv.reader(io.StringIO(decoded, newline="")))


def _rows_to_csv_text(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue()


def _extract_table_segments(
    rows: list[list[str]],
    *,
    sheet_name: str | None,
    char_offset: int,
) -> tuple[list[StructuredSegment], int]:
    if not rows:
        return [], char_offset
    md_table, clean_headers = _rows_to_markdown_table(rows)
    if not md_table:
        return [], char_offset
    row_count = max(len(rows) - 1, 1)
    seg = StructuredSegment(
        content=md_table,
        element_type="spreadsheet_rows",
        section_path=f"Sheet: {sheet_name}" if sheet_name else None,
        sheet_name=sheet_name,
        row_start=1,
        row_end=row_count,
        table_headers=clean_headers,
        char_start=char_offset,
        char_end=char_offset + len(md_table),
    )
    return [seg], char_offset + len(md_table) + 2


def extract_structured_segments(
    raw: bytes,
    ext: str,
    settings: Settings,
) -> ExtractedDocumentResult:
    """
    Extract normalized text and structure-preserving segments (pages, headings,
    tables, spreadsheet rows, and per-page OCR) using a private temp file cleaned
    deterministically in finally.
    """
    suffix = ext if ext.startswith(".") else f".{ext}"
    if os.getenv("VERCEL"):
        temp_dir = (Path(tempfile.gettempdir()) / "extract_ai_uploads").resolve()
        temp_dir.mkdir(parents=True, exist_ok=True)
    else:
        try:
            temp_dir = settings.upload_dir.resolve()
            temp_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            temp_dir = (Path(tempfile.gettempdir()) / "extract_ai_uploads").resolve()
            temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(temp_dir, 0o700)
    except OSError:
        pass
    tmp_path: Path | None = None
    prev_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with tempfile.NamedTemporaryFile(dir=temp_dir, suffix=suffix, delete=False) as tf:
            tf.write(raw)
            tmp_path = Path(tf.name)

        if suffix == ".pdf":
            segments: list[StructuredSegment] = []
            page_texts: list[str] = []
            ocr_pages = 0
            digital_pages = 0
            active_section: str | None = None
            cursor = 0

            with pymupdf.open(tmp_path) as pdf:
                page_count = int(pdf.page_count)
                for page_idx, page in enumerate(pdf, start=1):
                    raw_page_text = page.get_text("text").strip()
                    table_bboxes: list[tuple[float, float, float, float]] = []
                    page_table_segments: list[StructuredSegment] = []

                    try:
                        tables_finder = page.find_tables()
                        for tbl in getattr(tables_finder, "tables", []):
                            extracted_rows = tbl.extract() or []
                            md_table, headers = _rows_to_markdown_table(
                                [[str(cell or "") for cell in row] for row in extracted_rows]
                            )
                            if md_table:
                                if getattr(tbl, "bbox", None):
                                    table_bboxes.append(tuple(tbl.bbox))  # type: ignore[arg-type]
                                page_table_segments.append(
                                    StructuredSegment(
                                        content=md_table,
                                        element_type="table",
                                        page_start=page_idx,
                                        page_end=page_idx,
                                        section_path=active_section,
                                        row_start=1,
                                        row_end=max(len(extracted_rows) - 1, 1),
                                        table_headers=headers,
                                        char_start=cursor,
                                        char_end=cursor + len(md_table),
                                    )
                                )
                                cursor += len(md_table) + 2
                    except Exception:
                        # Table detection is best-effort per page; fall back cleanly to block text.
                        table_bboxes = []

                    if len(re.sub(r"\s+", "", raw_page_text)) >= 20 or page_table_segments:
                        digital_pages += 1
                        if raw_page_text:
                            page_texts.append(raw_page_text)
                        blocks = page.get_text("blocks") or []
                        blocks_sorted = sorted(blocks, key=lambda b: (round(float(b[1]), 1), round(float(b[0]), 1)))
                        for blk in blocks_sorted:
                            if len(blk) < 5:
                                continue
                            bx0, by0, bx1, by1, btext = float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3]), str(blk[4]).strip()
                            if not btext:
                                continue
                            inside_table = any(
                                bx0 >= tx0 - 4 and by0 >= ty0 - 4 and bx1 <= tx1 + 4 and by1 <= ty1 + 4
                                for tx0, ty0, tx1, ty1 in table_bboxes
                            )
                            if inside_table:
                                continue
                            first_line = btext.splitlines()[0]
                            is_head, head_title = _looks_like_heading(first_line)
                            if is_head and len(btext.splitlines()) <= 2:
                                active_section = head_title
                                segments.append(
                                    StructuredSegment(
                                        content=head_title,
                                        element_type="heading",
                                        page_start=page_idx,
                                        page_end=page_idx,
                                        section_path=active_section,
                                        char_start=cursor,
                                        char_end=cursor + len(head_title),
                                    )
                                )
                                cursor += len(head_title) + 2
                            else:
                                if is_head:
                                    active_section = head_title
                                segments.append(
                                    StructuredSegment(
                                        content=btext,
                                        element_type="paragraph",
                                        page_start=page_idx,
                                        page_end=page_idx,
                                        section_path=active_section,
                                        char_start=cursor,
                                        char_end=cursor + len(btext),
                                    )
                                )
                                cursor += len(btext) + 2
                        segments.extend(page_table_segments)
                    else:
                        if pytesseract is None:
                            ocr_text = ""
                        else:
                            pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                            with Image.open(io.BytesIO(pix.tobytes("png"))) as image:
                                tesseract_not_found = getattr(pytesseract, "TesseractNotFoundError", RuntimeError)
                                try:
                                    ocr_text = pytesseract.image_to_string(
                                        image, timeout=settings.extraction_timeout_seconds
                                    ).strip()
                                except tesseract_not_found:
                                    ocr_text = ""
                        if ocr_text:
                            ocr_pages += 1
                            page_texts.append(ocr_text)
                            segments.append(
                                StructuredSegment(
                                    content=ocr_text,
                                    element_type="ocr_page",
                                    page_start=page_idx,
                                    page_end=page_idx,
                                    section_path=active_section,
                                    char_start=cursor,
                                    char_end=cursor + len(ocr_text),
                                )
                            )
                            cursor += len(ocr_text) + 2

            if ocr_pages > 0 and digital_pages > 0:
                method = "PyMuPDF + Tesseract OCR (mixed PDF)"
            elif ocr_pages > 0:
                method = "Tesseract OCR (scanned PDF)"
            else:
                method = "PyMuPDF"
            return ExtractedDocumentResult(
                text="\n\n".join(page_texts).strip(),
                method=method,
                page_count=page_count,
                segments=segments,
            )

        if suffix == ".docx":
            doc = DocxDocument(tmp_path)
            segments = []
            text_chunks: list[str] = []
            heading_stack: list[tuple[int, str]] = []
            cursor = 0

            for child in doc.element.body.iterchildren():
                if isinstance(child, CT_P):
                    para = DocxParagraph(child, doc)
                    p_text = para.text.strip()
                    if not p_text:
                        continue
                    text_chunks.append(p_text)
                    style_name = (para.style.name or "") if para.style else ""
                    heading_match = re.match(r"Heading\s*(\d+)", style_name, re.I)
                    if heading_match or style_name.lower() == "title":
                        level = int(heading_match.group(1)) if heading_match else 1
                        heading_stack = [(lvl, txt) for lvl, txt in heading_stack if lvl < level]
                        heading_stack.append((level, p_text))
                        sec_path = " > ".join(txt for _, txt in heading_stack)
                        segments.append(
                            StructuredSegment(
                                content=p_text,
                                element_type="heading",
                                section_path=sec_path,
                                char_start=cursor,
                                char_end=cursor + len(p_text),
                            )
                        )
                    else:
                        is_head, head_title = _looks_like_heading(p_text)
                        if is_head:
                            heading_stack = [(1, head_title)]
                        sec_path = " > ".join(txt for _, txt in heading_stack) if heading_stack else None
                        segments.append(
                            StructuredSegment(
                                content=p_text,
                                element_type="heading" if is_head else "paragraph",
                                section_path=sec_path,
                                char_start=cursor,
                                char_end=cursor + len(p_text),
                            )
                        )
                    cursor += len(p_text) + 1
                elif isinstance(child, CT_Tbl):
                    tbl = DocxTable(child, doc)
                    raw_rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
                    for row in raw_rows:
                        text_chunks.append(" | ".join(row))
                    md_table, headers = _rows_to_markdown_table(raw_rows)
                    if md_table:
                        sec_path = " > ".join(txt for _, txt in heading_stack) if heading_stack else None
                        segments.append(
                            StructuredSegment(
                                content=md_table,
                                element_type="table",
                                section_path=sec_path,
                                row_start=1,
                                row_end=max(len(raw_rows) - 1, 1),
                                table_headers=headers,
                                char_start=cursor,
                                char_end=cursor + len(md_table),
                            )
                        )
                        cursor += len(md_table) + 1

            return ExtractedDocumentResult(
                text="\n".join(text_chunks).strip(),
                method="python-docx",
                page_count=None,
                segments=segments,
            )

        if suffix == ".txt":
            full_text = tmp_path.read_text(encoding="utf-8", errors="replace").strip()
            segments = []
            active_section: str | None = None
            cursor = 0
            for block in re.split(r"\n\s*\n", full_text):
                btext = block.strip()
                if not btext:
                    continue
                first_line = btext.splitlines()[0]
                is_head, head_title = _looks_like_heading(first_line)
                if is_head:
                    active_section = head_title
                segments.append(
                    StructuredSegment(
                        content=head_title if (is_head and len(btext.splitlines()) == 1) else btext,
                        element_type="heading" if (is_head and len(btext.splitlines()) == 1) else "paragraph",
                        section_path=active_section,
                        char_start=cursor,
                        char_end=cursor + len(btext),
                    )
                )
                cursor += len(btext) + 2
            return ExtractedDocumentResult(
                text=full_text,
                method="UTF-8 text",
                page_count=None,
                segments=segments,
            )

        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
            if pytesseract is None:
                raise ValidationRejectedError(
                    "Image OCR requires Tesseract (unavailable in serverless mode). Upload PDF, DOCX, TXT, CSV, or XLSX files.",
                    code="ocr_unavailable",
                    status_code=422,
                )
            tesseract_not_found = getattr(pytesseract, "TesseractNotFoundError", RuntimeError)
            with Image.open(tmp_path) as image:
                try:
                    ocr_text = pytesseract.image_to_string(
                        image, timeout=settings.extraction_timeout_seconds
                    ).strip()
                except tesseract_not_found as exc:
                    raise ValidationRejectedError(
                        "Image OCR requires Tesseract binary on the host.",
                        code="ocr_unavailable",
                        status_code=422,
                    ) from exc
            segs = (
                [
                    StructuredSegment(
                        content=ocr_text,
                        element_type="ocr_page",
                        page_start=1,
                        page_end=1,
                        char_start=0,
                        char_end=len(ocr_text),
                    )
                ]
                if ocr_text
                else []
            )
            return ExtractedDocumentResult(
                text=ocr_text,
                method="Tesseract OCR",
                page_count=1,
                segments=segs,
            )

        if suffix == ".csv":
            rows = _decode_csv_rows(tmp_path.read_bytes())
            csv_text = _rows_to_csv_text(rows)
            segs, _ = _extract_table_segments(rows, sheet_name=None, char_offset=0)
            return ExtractedDocumentResult(
                text=csv_text,
                method="CSV parser",
                page_count=None,
                segments=segs,
            )

        if suffix == ".xlsx":
            from openpyxl import load_workbook

            wb = load_workbook(tmp_path, read_only=True, data_only=True)
            try:
                sheet_names = list(wb.sheetnames)
                chunks: list[str] = []
                all_segs: list[StructuredSegment] = []
                offset = 0
                for sheet_name in sheet_names:
                    ws = wb[sheet_name]
                    rows = [
                        [("" if cell is None else str(cell)) for cell in row]
                        for row in ws.iter_rows(values_only=True)
                    ]
                    chunks.append(f"Sheet: {sheet_name}\n{_rows_to_csv_text(rows)}")
                    segs, offset = _extract_table_segments(rows, sheet_name=str(sheet_name), char_offset=offset)
                    all_segs.extend(segs)
            finally:
                wb.close()
            return ExtractedDocumentResult(
                text="\n\n".join(chunks),
                method="OpenPyXL Excel parser",
                page_count=len(sheet_names),
                segments=all_segs,
            )

        raise ValidationRejectedError("Unsupported file type.", code="unsupported_file_type", status_code=415)
    finally:
        Image.MAX_IMAGE_PIXELS = prev_pixels
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def extract_text_from_bytes(
    raw: bytes,
    ext: str,
    settings: Settings,
) -> tuple[str, str, int | None]:
    """
    Extract text from validated document bytes using a private temporary file
    that is always deleted in finally.
    """
    result = extract_structured_segments(raw, ext, settings)
    return result.text, result.method, result.page_count


def extract_fields(text: str, filename: str) -> dict[str, Any]:
    """Conservative heuristic field extraction preserving legacy field structure."""
    raw_emails = re.findall(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text, re.I)
    emails = sorted(
        {
            e.lower()
            for e in raw_emails
            if not e.lower().endswith((".png", ".jpg", ".jpeg")) and "c2pa" not in e and "w3.org" not in e
        }
    )

    raw_phones = re.findall(
        r"(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?)?\d{3,4}[-.\s]?\d{3,4}(?:[-.\s]?\d{1,4})?",
        text,
    )
    valid_phones = set()
    for p in raw_phones:
        cleaned = re.sub(r"^[^\d+]+|[^\d]+$", "", p.strip())
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) < 7 or len(digits) > 15:
            continue
        if len(cleaned.split(".")) > 2 and not cleaned.startswith("+"):
            continue
        if re.match(r"^\d{4}[-./]\d{2}[-./]\d{2,4}$", cleaned):
            continue
        valid_phones.add(cleaned)
    phones = sorted(valid_phones)

    raw_urls = re.findall(r"https?://[^\s<>\])}]+", text, re.I)
    valid_urls = set()
    for u in raw_urls:
        u = re.sub(r"[.,;!?)]+$", "", u)
        if any(ign in u for ign in ("w3.org", "c2pa.ssl.com", "iptc.org", "ns.adobe.com", "schema.org", "openxmlformats.org")):
            continue
        if u.lower().startswith(("http://", "https://")):
            valid_urls.add(u)
    for profile in re.findall(r"(?:github\.com|linkedin\.com/in)/[a-zA-Z0-9_-]+", text, re.I):
        valid_urls.add(f"https://{profile}")
    urls = sorted(valid_urls)

    dates = sorted(
        set(
            re.findall(
                r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
                r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
                r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
                r"\s+\d{1,2},?\s+\d{4})\b",
                text,
                re.I,
            )
        )
    )

    currency_matches = re.findall(r"(?:₹|Rs\.?|INR|\$|USD|€|EUR|£|GBP)\s?[\d,]+(?:\.\d{1,2})?", text, re.I)
    valid_currency = set()
    for c in currency_matches:
        c = c.strip()
        if c in ("$0", "$00", "$,,") or re.search(r"[\$€£₹][,\.\s]*$", c):
            continue
        if re.search(r"\d", c):
            valid_currency.add(c)
    currency = sorted(valid_currency)

    headings = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or len(stripped) > 70 or len(stripped) < 3:
            continue
        letter_count = len(re.findall(r"[A-Za-z]", stripped))
        if letter_count < 2 or (letter_count / len(stripped)) < 0.4:
            continue
        if any(ign in stripped for ign in ("http://", "https://", "@", "www.", ".com")):
            continue
        if re.match(r"^[\[({<+*].*[\])}>+*]$", stripped):
            continue
        is_colon = stripped.endswith(":")
        is_upper = stripped == stripped.upper() and letter_count >= 3
        is_title = bool(re.match(r"^[A-Z][a-z]+(\s+[A-Z][a-z]+)*$", stripped)) and len(stripped.split()) <= 6
        is_known = bool(
            re.match(
                r"^(summary|professional summary|technical skills|skills|work experience|experience|education|projects|certifications|awards|publications|contact|languages|profile|about|overview)",
                stripped,
                re.I,
            )
        )
        if is_colon or is_upper or is_title or is_known:
            candidate = re.sub(r"[:\-–—*#]+$", "", stripped).strip()
            if len(candidate) >= 3 and candidate not in headings:
                headings.append(candidate)

    identifiers = sorted(
        set(
            re.findall(r"\b[A-Z]{2,6}-\d{2,6}(?:-[A-Z0-9]{1,8})?\b", text)
        )
    )[:40]

    names = sorted(
        {
            match.group(1).strip(" .;,")
            for match in re.finditer(
                r"(?:Authorized Representative|Client Signatory|Prepared By|Signed By|Attention|Attn|Account Owner|Primary Contact)[ \t]*:[ \t]*([A-Z][a-zA-Z.'-]+(?:[ \t]+[A-Z][a-zA-Z.'-]+){1,3})",
                text,
            )
        }
    )[:30]

    addresses = sorted(
        {
            line.strip()
            for line in text.splitlines()
            if 10 <= len(line.strip()) <= 140
            and (
                re.match(r"^(?:Address|Location|Office)\s*:\s*\S+", line.strip(), re.I)
                or re.search(r"\b\d{1,5}\s+[A-Z0-9][a-zA-Z0-9.\s]{2,40}\s(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Drive|Dr\.?|Lane|Ln\.?|Suite|Ste\.?|Floor|Parkway)\b", line)
            )
        }
    )[:20]

    preview_lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {
        "filename": filename,
        "emails": emails,
        "phone_numbers": phones,
        "urls": urls,
        "dates": dates,
        "currency_values": currency,
        "possible_headings": headings[:40],
        "identifiers": identifiers,
        "names": names,
        "addresses": addresses,
        "line_count": len(text.splitlines()),
        "word_count": len(re.findall(r"\b\w+\b", text)),
        "preview": "\n".join(preview_lines[:8])[:1200],
        "note": "Automatic heuristic extraction. Review all fields before relying on them.",
    }


def export_fields_to_csv_bytes(fields: dict[str, Any]) -> bytes:
    """Serialize extracted fields to UTF-8-SIG CSV with formula-injection neutralization."""
    import json

    rows = []
    for key, value in fields.items():
        if isinstance(value, list):
            formatted = "; ".join(str(item) for item in value)
        elif isinstance(value, (dict, bool)):
            formatted = json.dumps(value, ensure_ascii=False)
        else:
            formatted = str(value) if value is not None else ""
        rows.append({"field": neutralize_csv_cell(key), "value": neutralize_csv_cell(formatted)})

    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=["field", "value"])
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")
