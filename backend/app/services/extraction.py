"""Text extraction and chunking for knowledge bases.

PDF extraction uses PyMuPDF. Scanned PDFs and photographs need OCR, which is a
separate provider.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pymupdf

from app.core.errors import UnsupportedMediaType

TEXT_TYPES = {"text/plain", "text/markdown"}
PDF_TYPES = {"application/pdf"}
MAX_EXTRACTED_CHARS = 400_000


def _extract_pdf(path: Path) -> str:
    parts: list[str] = []
    total = 0
    with pymupdf.open(path) as document:
        for page in document:
            text = page.get_text("text")
            parts.append(text)
            total += len(text)
            if total > MAX_EXTRACTED_CHARS:
                break
    return "\n".join(parts)[:MAX_EXTRACTED_CHARS]


def extract_text_sync(path: Path, content_type: str) -> str:
    normalized = (content_type or "").split(";")[0].strip().lower()
    if normalized in TEXT_TYPES:
        raw = path.read_bytes()[: MAX_EXTRACTED_CHARS * 4]
        return raw.decode("utf-8", errors="replace")[:MAX_EXTRACTED_CHARS]
    if normalized in PDF_TYPES:
        return _extract_pdf(path)
    raise UnsupportedMediaType("Text extraction supports PDF, plain text and Markdown only.")


async def extract_text(path: Path, content_type: str) -> str:
    # PDF parsing is CPU bound; keep it off the event loop.
    return await asyncio.to_thread(extract_text_sync, path, content_type)


def chunk_text(
    text: str, *, chunk_size: int = 1200, overlap: int = 150
) -> list[tuple[int, int, str]]:
    """Split text into overlapping character chunks.

    Returns (start, end, content) tuples. Whitespace-only chunks are dropped.
    """
    if chunk_size <= overlap:
        raise ValueError("chunk_size must be larger than overlap")
    chunks: list[tuple[int, int, str]] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        content = text[start:end].strip()
        if content:
            chunks.append((start, end, content))
        if end >= length:
            break
        start = end - overlap
    return chunks
