from __future__ import annotations

import pymupdf
import pytest

from app.core.errors import UnsupportedMediaType
from app.services.extraction import chunk_text, extract_text, extract_text_sync


def test_chunk_text_overlaps_and_skips_blank():
    text = "a" * 50 + " " * 2000 + "b" * 50
    chunks = chunk_text(text, chunk_size=100, overlap=20)
    assert len(chunks) >= 2
    assert all(content.strip() for _, _, content in chunks)
    assert chunks[0][2].startswith("a")


def test_chunk_size_must_exceed_overlap():
    with pytest.raises(ValueError):
        chunk_text("abc", chunk_size=10, overlap=10)


def test_extract_plain_text(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("Present perfect tense: have + past participle.", encoding="utf-8")
    text = extract_text_sync(path, "text/plain")
    assert "Present perfect" in text


def test_extract_pdf(tmp_path):
    path = tmp_path / "worksheet.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "English tenses worksheet")
    document.save(path)
    document.close()

    text = extract_text_sync(path, "application/pdf")
    assert "English tenses" in text


def test_extract_rejects_images(tmp_path):
    path = tmp_path / "scan.png"
    path.write_bytes(b"\x89PNG\r\n")
    with pytest.raises(UnsupportedMediaType):
        extract_text_sync(path, "image/png")


async def test_extract_text_uses_pdf_parser(tmp_path):
    path = tmp_path / "doc.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Fraction addition")
    document.save(path)
    document.close()

    assert "Fraction addition" in await extract_text(path, "application/pdf")
