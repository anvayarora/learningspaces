from __future__ import annotations

import hashlib

import pytest

from app.core.errors import NotFound, PayloadTooLarge, UnsupportedMediaType
from app.services.storage import LocalStorageProvider, sanitize_filename


class FakeStream:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = list(chunks)

    async def read(self, size: int) -> bytes:  # noqa: ARG002
        return self.chunks.pop(0) if self.chunks else b""


async def test_save_stream_writes_file_and_checksum(tmp_path):
    provider = LocalStorageProvider(tmp_path)
    data = b"%PDF-1.7 sample bytes"
    stored = await provider.save_stream(
        FakeStream([data]),
        category="uploads",
        original_filename="../../homework scan.pdf",
        content_type="application/pdf",
        max_bytes=1024,
    )
    assert stored.size == len(data)
    assert stored.sha256 == hashlib.sha256(data).hexdigest()
    assert stored.original_filename == "homework_scan.pdf"
    assert stored.key.startswith("uploads/")
    assert ".." not in stored.key
    assert await provider.read_bytes(stored.key) == data
    assert provider.absolute_path(stored.key).is_file()


async def test_type_must_match_extension(tmp_path):
    provider = LocalStorageProvider(tmp_path)
    with pytest.raises(UnsupportedMediaType):
        await provider.save_stream(
            FakeStream([b"x"]),
            category="uploads",
            original_filename="notes.txt",
            content_type="image/png",
            max_bytes=1024,
        )
    with pytest.raises(UnsupportedMediaType):
        await provider.save_stream(
            FakeStream([b"x"]),
            category="uploads",
            original_filename="notes.exe",
            content_type="application/octet-stream",
            max_bytes=1024,
        )


async def test_size_limit_removes_partial_file(tmp_path):
    provider = LocalStorageProvider(tmp_path)
    with pytest.raises(PayloadTooLarge):
        await provider.save_stream(
            FakeStream([b"a" * 800, b"b" * 800]),
            category="uploads",
            original_filename="big.png",
            content_type="image/png",
            max_bytes=1000,
        )
    uploads = list((tmp_path / "uploads").rglob("*.png"))
    assert uploads == []


async def test_unknown_key_is_rejected(tmp_path):
    provider = LocalStorageProvider(tmp_path)
    with pytest.raises(NotFound):
        await provider.read_bytes("../outside.txt")
    await provider.delete("uploads/missing.png")  # deleting a missing file is fine


def test_sanitize_filename():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("my work (1).png") == "my_work_1_.png"
    assert sanitize_filename("") == "upload"
