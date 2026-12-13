"""OCR provider interface, deterministic mock and Azure Document Intelligence.

OCR output is derived data. The original upload is never modified.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakKeyDictionary

import httpx

from app.core.config import Settings
from app.core.errors import ProviderUnavailable

AZURE_API_VERSION = "2024-11-30"

# One limiter per event loop and limit, shared by every provider instance in the
# worker. Building a provider per request must not create a new semaphore.
# Weak keys avoid reusing an id (or a closed loop) in later test/app loops.
_SHARED_LIMITERS: WeakKeyDictionary = WeakKeyDictionary()


def shared_ocr_limiter(max_concurrency: int) -> asyncio.Semaphore:
    """Return the process-wide limiter for the running event loop."""
    loop = asyncio.get_running_loop()
    per_loop = _SHARED_LIMITERS.get(loop)
    if per_loop is None:
        per_loop = {}
        _SHARED_LIMITERS[loop] = per_loop
    limiter = per_loop.get(max_concurrency)
    if limiter is None:
        limiter = asyncio.Semaphore(max_concurrency)
        per_loop[max_concurrency] = limiter
    return limiter


@dataclass(frozen=True)
class OcrOutput:
    text: str
    provider: str
    confidence: float | None


class OcrProvider(ABC):
    name: str

    @abstractmethod
    async def extract(self, path: Path, content_type: str) -> OcrOutput:
        """Extract text from an image or PDF. Raises ProviderUnavailable on failure."""


class MockOcrProvider(OcrProvider):
    """Deterministic OCR used locally. It never claims to read real handwriting."""

    name = "mock"

    async def extract(self, path: Path, content_type: str) -> OcrOutput:
        name = path.name
        return OcrOutput(
            text=(
                "[MOCK OCR OUTPUT - not a transcription]\n"
                f"File: {name}\n"
                "This deterministic placeholder is for development and tests only."
            ),
            provider=self.name,
            confidence=0.0,
        )


class AzureDocumentIntelligenceProvider(OcrProvider):
    """Calls the Azure prebuilt-read model. Not verified: no credentials exist."""

    name = "azure"

    def __init__(
        self,
        *,
        endpoint: str | None,
        key: str | None,
        timeout_seconds: float = 45.0,
        max_polls: int = 30,
        poll_interval: float = 1.0,
        max_concurrency: int = 2,
        max_file_bytes: int = 20 * 1024 * 1024,
    ) -> None:
        self.endpoint = (endpoint or "").rstrip("/")
        self._key = key
        self._timeout = timeout_seconds
        self._max_polls = max_polls
        self._poll_interval = poll_interval
        self._max_file_bytes = max_file_bytes
        # Bound concurrent provider calls across all requests in this worker.
        self._max_concurrency = max_concurrency

    @property
    def limiter(self) -> asyncio.Semaphore:
        return shared_ocr_limiter(self._max_concurrency)

    async def extract(self, path: Path, content_type: str) -> OcrOutput:
        if not self.endpoint or not self._key:
            raise ProviderUnavailable("Azure Document Intelligence is not configured.")

        try:
            size = path.stat().st_size
        except OSError as exc:
            raise ProviderUnavailable("The upload could not be read for OCR.") from exc
        if size > self._max_file_bytes:
            raise ProviderUnavailable(
                f"The upload is larger than the {self._max_file_bytes} byte OCR limit."
            )

        url = (
            f"{self.endpoint}/documentintelligence/documentModels/prebuilt-read:analyze"
            f"?api-version={AZURE_API_VERSION}"
        )
        headers = {"Ocp-Apim-Subscription-Key": self._key}
        try:
            async with self.limiter:
                return await self._analyze(path, content_type, url, headers)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Azure OCR request failed.") from exc

    async def _analyze(self, path: Path, content_type: str, url: str, headers: dict) -> OcrOutput:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                with path.open("rb") as handle:
                    # Bounded read: never allocate more than the configured limit.
                    body = handle.read(self._max_file_bytes + 1)
                if len(body) > self._max_file_bytes:
                    raise ProviderUnavailable("The upload exceeds the OCR size limit.")
                response = await client.post(
                    url,
                    headers={**headers, "Content-Type": content_type},
                    content=body,
                )
                if response.status_code == 429:
                    raise ProviderUnavailable("Azure OCR rate limit reached.")
                if response.status_code >= 400:
                    raise ProviderUnavailable(
                        f"Azure OCR rejected the request ({response.status_code})."
                    )
                operation_url = response.headers.get("operation-location")
                if not operation_url:
                    raise ProviderUnavailable("Azure OCR returned no operation location.")

                for _ in range(self._max_polls):
                    await asyncio.sleep(self._poll_interval)
                    poll = await client.get(operation_url, headers=headers)
                    if poll.status_code >= 400:
                        raise ProviderUnavailable("Azure OCR polling failed.")
                    body = poll.json()
                    status = body.get("status")
                    if status == "succeeded":
                        return self._parse(body)
                    if status == "failed":
                        raise ProviderUnavailable("Azure OCR reported failure.")
        except ProviderUnavailable:
            raise

    @staticmethod
    def _parse(body: dict) -> OcrOutput:
        result = body.get("analyzeResult", {})
        lines: list[str] = []
        confidences: list[float] = []
        for page in result.get("pages", []):
            for line in page.get("lines", []):
                content = line.get("content")
                if content:
                    lines.append(content)
                for word in line.get("words", []):
                    if isinstance(word.get("confidence"), (int, float)):
                        confidences.append(float(word["confidence"]))
        confidence = round(sum(confidences) / len(confidences), 4) if confidences else None
        return OcrOutput(text="\n".join(lines), provider="azure", confidence=confidence)


def build_ocr_provider(settings: Settings, name: str | None = None) -> OcrProvider:
    selected = (name or settings.ocr_provider or "mock").lower()
    if selected == "azure":
        # Disabled by default. The real provider is not enabled on the VPS until
        # its memory use and failure handling have been verified.
        if not settings.ocr_azure_enabled:
            raise ProviderUnavailable(
                "Azure OCR is disabled until its resource use is verified."
            )
        return AzureDocumentIntelligenceProvider(
            endpoint=settings.azure_document_intelligence_endpoint,
            key=settings.azure_document_intelligence_key,
            timeout_seconds=settings.ocr_timeout_seconds,
            max_concurrency=settings.ocr_max_concurrency,
            max_file_bytes=settings.ocr_max_file_bytes,
        )
    if selected == "mock":
        return MockOcrProvider()
    raise ProviderUnavailable(f"Unknown OCR provider: {selected}")
