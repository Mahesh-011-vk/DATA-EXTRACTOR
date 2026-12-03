from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.services.extraction import StructuredSegment


@dataclass(frozen=True, slots=True)
class DocumentChunkDraft:
    chunk_index: int
    content: str
    content_hash: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_path: str | None
    sheet_name: str | None
    row_start: int | None
    row_end: int | None
    element_type: str
    char_start: int | None
    char_end: int | None
    metadata_json: dict[str, object]


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"\(\[])")


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token counter aligned closely with BPE subword density."""
    words = re.findall(r"\S+", text)
    if not words:
        return 0
    # Empirical multiplier ~1.3 tokens/word balances prose, numbers, and identifiers consistently.
    return max(len(words), int(round(len(words) * 1.25)))


def compute_content_hash(content: str) -> str:
    normalized = re.sub(r"\s+", " ", content).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _split_sentences_bounded(text: str, max_tokens: int) -> list[str]:
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]
    if not sentences:
        sentences = [text.strip()]

    out: list[str] = []
    for sent in sentences:
        if estimate_tokens(sent) <= max_tokens:
            out.append(sent)
            continue
        words = sent.split()
        step = max(20, int(max_tokens / 1.25))
        for idx in range(0, len(words), step):
            piece = " ".join(words[idx : idx + step]).strip()
            if piece:
                out.append(piece)
    return out


def _split_table_preserving_header(segment: StructuredSegment, max_tokens: int) -> list[StructuredSegment]:
    lines = [ln for ln in segment.content.splitlines() if ln.strip()]
    if len(lines) <= 3 or estimate_tokens(segment.content) <= max_tokens:
        return [segment]

    # Markdown tables start with header + separator row ("| --- | ---")
    has_md_header = len(lines) >= 2 and set(lines[1].replace("|", "").replace("-", "").replace(":", "").strip()) == set()
    header_lines = lines[:2] if has_md_header else lines[:1]
    body_lines = lines[len(header_lines) :]
    header_prefix = "\n".join(header_lines)
    header_tokens = estimate_tokens(header_prefix)

    pieces: list[StructuredSegment] = []
    cur_rows: list[str] = []
    cur_tokens = header_tokens
    row_offset = 0

    for idx, row_line in enumerate(body_lines):
        row_tokens = estimate_tokens(row_line)
        if cur_rows and cur_tokens + row_tokens > max_tokens:
            block = header_prefix + "\n" + "\n".join(cur_rows)
            r_start = (segment.row_start or 1) + row_offset
            r_end = r_start + len(cur_rows) - 1
            pieces.append(
                StructuredSegment(
                    content=block,
                    element_type=segment.element_type,
                    page_start=segment.page_start,
                    page_end=segment.page_end,
                    section_path=segment.section_path,
                    sheet_name=segment.sheet_name,
                    row_start=r_start,
                    row_end=r_end,
                    table_headers=segment.table_headers,
                    char_start=segment.char_start,
                    char_end=segment.char_end,
                )
            )
            row_offset = idx
            cur_rows = [row_line]
            cur_tokens = header_tokens + row_tokens
        else:
            cur_rows.append(row_line)
            cur_tokens += row_tokens

    if cur_rows:
        block = header_prefix + "\n" + "\n".join(cur_rows)
        r_start = (segment.row_start or 1) + row_offset
        r_end = r_start + len(cur_rows) - 1
        pieces.append(
            StructuredSegment(
                content=block,
                element_type=segment.element_type,
                page_start=segment.page_start,
                page_end=segment.page_end,
                section_path=segment.section_path,
                sheet_name=segment.sheet_name,
                row_start=r_start,
                row_end=r_end,
                table_headers=segment.table_headers,
                char_start=segment.char_start,
                char_end=segment.char_end,
            )
        )
    return pieces


def chunk_structured_segments(
    segments: list[StructuredSegment],
    *,
    filename: str,
    department_id: str | None = None,
    chunk_size: int = 700,
    chunk_overlap: int = 100,
) -> list[DocumentChunkDraft]:
    """
    Create structure-aware chunks preserving headings, tables, pages, and spreadsheet rows
    while enforcing bounded chunk sizes and configurable overlap.
    """
    if not segments:
        return []

    expanded: list[StructuredSegment] = []
    for seg in segments:
        clean = seg.content.strip()
        if not clean:
            continue
        if seg.element_type in {"table", "spreadsheet_rows"} and estimate_tokens(clean) > chunk_size:
            expanded.extend(_split_table_preserving_header(seg, chunk_size))
        elif estimate_tokens(clean) > chunk_size:
            for sentence in _split_sentences_bounded(clean, chunk_size):
                expanded.append(
                    StructuredSegment(
                        content=sentence,
                        element_type=seg.element_type,
                        page_start=seg.page_start,
                        page_end=seg.page_end,
                        section_path=seg.section_path,
                        sheet_name=seg.sheet_name,
                        row_start=seg.row_start,
                        row_end=seg.row_end,
                        table_headers=seg.table_headers,
                        char_start=seg.char_start,
                        char_end=seg.char_end,
                    )
                )
        else:
            expanded.append(seg)

    drafts: list[DocumentChunkDraft] = []
    buf: list[StructuredSegment] = []
    buf_tokens = 0

    def _flush_buffer(segments_to_flush: list[StructuredSegment]) -> None:
        if not segments_to_flush:
            return
        body_parts: list[str] = []
        active_section = next((s.section_path for s in segments_to_flush if s.section_path), None)
        if active_section and not segments_to_flush[0].content.startswith(active_section):
            body_parts.append(f"[{active_section}]")
        body_parts.extend(s.content.strip() for s in segments_to_flush if s.content.strip())
        content = "\n\n".join(body_parts).strip()
        if not content:
            return

        pages = [p for s in segments_to_flush for p in (s.page_start, s.page_end) if p is not None]
        rows = [r for s in segments_to_flush for r in (s.row_start, s.row_end) if r is not None]
        chars = [c for s in segments_to_flush for c in (s.char_start, s.char_end) if c is not None]
        sheet_names = [s.sheet_name for s in segments_to_flush if s.sheet_name]
        elem_types = {s.element_type for s in segments_to_flush}
        element_type = "table" if "table" in elem_types else (
            "spreadsheet_rows" if "spreadsheet_rows" in elem_types else (
                "ocr_page" if "ocr_page" in elem_types else segments_to_flush[-1].element_type
            )
        )
        headers = [h for s in segments_to_flush if s.table_headers for h in s.table_headers]
        drafts.append(
            DocumentChunkDraft(
                chunk_index=len(drafts),
                content=content,
                content_hash=compute_content_hash(content),
                token_count=estimate_tokens(content),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
                section_path=active_section,
                sheet_name=sheet_names[0] if sheet_names else None,
                row_start=min(rows) if rows else None,
                row_end=max(rows) if rows else None,
                element_type=element_type,
                char_start=min(chars) if chars else None,
                char_end=max(chars) if chars else None,
                metadata_json={
                    "filename": filename,
                    "department_id": department_id,
                    "section_heading": active_section,
                    "table_headers": headers[:30] if headers else None,
                },
            )
        )

    for seg in expanded:
        seg_tokens = estimate_tokens(seg.content)
        current_sheet = buf[0].sheet_name if buf else None
        current_page = buf[-1].page_end if buf else None
        prev_is_structured = buf[-1].element_type in {"table", "spreadsheet_rows"} if buf else False
        cur_is_structured = seg.element_type in {"table", "spreadsheet_rows"}
        is_structural_break = bool(
            buf
            and (
                seg.element_type == "heading"
                or (seg.sheet_name != current_sheet)
                or (cur_is_structured != prev_is_structured)
                or (seg.element_type == "ocr_page" and buf[-1].element_type != "ocr_page")
                or (buf[-1].element_type == "ocr_page" and seg.element_type != "ocr_page")
                or (
                    seg.page_start is not None
                    and current_page is not None
                    and seg.page_start != current_page
                    and (
                        buf_tokens >= int(chunk_size * 0.5)
                        or seg.element_type == "ocr_page"
                        or buf[-1].element_type == "ocr_page"
                    )
                )
            )
        )

        if buf and (buf_tokens + seg_tokens > chunk_size or is_structural_break):
            _flush_buffer(buf)
            # Carry structured trailing overlap across prose segments in the same sheet/type
            overlap_buf: list[StructuredSegment] = []
            if chunk_overlap > 0 and not is_structural_break:
                overlap_tok = 0
                for tail in reversed(buf):
                    t = estimate_tokens(tail.content)
                    if overlap_tok + t > chunk_overlap:
                        break
                    overlap_buf.insert(0, tail)
                    overlap_tok += t
            buf = overlap_buf
            buf_tokens = sum(estimate_tokens(item.content) for item in buf)

        buf.append(seg)
        buf_tokens += seg_tokens

    _flush_buffer(buf)
    return drafts
