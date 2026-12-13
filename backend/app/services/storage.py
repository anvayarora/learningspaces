"""Storage provider interface with a local-filesystem implementation.

Business logic only depends on StorageProvider, so object storage can replace
local disk later without changes to routes or services. Files are streamed in
chunks and never loaded fully into memory.
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import NotFound, PayloadTooLarge, UnsupportedMediaType

CATEGORIES = {"uploads", "ocr", "materials"}

# Content types accepted for uploads. Extension checks alone are not trusted.
ALLOWED_UPLOAD_TYPES: dict[str, set[str]] = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
    "image/heic": {".heic"},
    "application/pdf": {".pdf"},
}

ALLOWED_MATERIAL_TYPES: dict[str, set[str]] = {
    **ALLOWED_UPLOAD_TYPES,
    "text/plain": {".txt"},
    "text/markdown": {".md"},
}

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class StoredFile:
    key: str
    size: int
    sha256: str
    content_type: str
    original_filename: str


class StorageProvider(ABC):
    @abstractmethod
    async def save_stream(
        self,
        stream,
        *,
        category: str,
        original_filename: str,
        content_type: str,
        max_bytes: int,
        allowed_types: dict[str, set[str]] | None = None,
    ) -> StoredFile:
        """Store a stream, enforcing type and size limits."""

    @abstractmethod
    def absolute_path(self, key: str) -> Path:
        """Return a local path for a stored key (local provider only)."""

    @abstractmethod
    async def read_bytes(self, key: str) -> bytes:
        """Read a stored file. Used only for small, bounded files."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a stored file. Missing files are ignored."""


def validate_upload_type(
    filename: str, content_type: str, allowed: dict[str, set[str]] | None = None
) -> None:
    allowed = allowed or ALLOWED_UPLOAD_TYPES
    normalized = (content_type or "").split(";")[0].strip().lower()
    extension = Path(filename or "").suffix.lower()
    if normalized not in allowed:
        raise UnsupportedMediaType("This file type is not supported.")
    if extension not in allowed[normalized]:
        raise UnsupportedMediaType("The file extension does not match its declared type.")


def sanitize_filename(filename: str) -> str:
    name = Path(filename or "upload").name
    cleaned = _SAFE_NAME.sub("_", name).strip("._") or "upload"
    return cleaned[:120]


class LocalStorageProvider(StorageProvider):
    """Stores files under STORAGE_ROOT/{category}/yyyy/mm/."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def _category_dir(self, category: str) -> Path:
        if category not in CATEGORIES:
            raise ValueError(f"Unknown storage category: {category}")
        path = self.root / category
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _resolve_key(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        if self.root not in candidate.parents:
            raise NotFound("Stored file was not found.")
        return candidate

    async def save_stream(
        self,
        stream,
        *,
        category: str,
        original_filename: str,
        content_type: str,
        max_bytes: int,
        allowed_types: dict[str, set[str]] | None = None,
    ) -> StoredFile:
        validate_upload_type(original_filename, content_type, allowed_types)
        safe_name = sanitize_filename(original_filename)
        suffix = Path(safe_name).suffix.lower()
        self._category_dir(category)
        key = f"{category}/{uuid.uuid4().hex}{suffix}"
        target = self._resolve_key(key)
        target.parent.mkdir(parents=True, exist_ok=True)

        digest = hashlib.sha256()
        size = 0
        try:
            with target.open("wb") as handle:
                while True:
                    chunk = await stream.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise PayloadTooLarge(f"File exceeds the {max_bytes} byte upload limit.")
                    digest.update(chunk)
                    handle.write(chunk)
            if size == 0:
                raise UnsupportedMediaType("The uploaded file is empty.")
        except Exception:
            target.unlink(missing_ok=True)
            raise

        try:
            os.chmod(target, 0o640)
        except OSError:
            pass

        return StoredFile(
            key=key,
            size=size,
            sha256=digest.hexdigest(),
            content_type=content_type.split(";")[0].strip().lower(),
            original_filename=safe_name,
        )

    def absolute_path(self, key: str) -> Path:
        return self._resolve_key(key)

    async def read_bytes(self, key: str) -> bytes:
        path = self._resolve_key(key)
        if not path.is_file():
            raise NotFound("Stored file was not found.")
        return path.read_bytes()

    async def delete(self, key: str) -> None:
        try:
            path = self._resolve_key(key)
        except NotFound:
            return
        path.unlink(missing_ok=True)


def build_storage(root: Path) -> StorageProvider:
    return LocalStorageProvider(root)
