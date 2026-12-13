"""The OCR limiter must be shared per worker, not per request."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.services.ocr import (
    AzureDocumentIntelligenceProvider,
    OcrOutput,
    shared_ocr_limiter,
)


def _provider(limit: int = 2) -> AzureDocumentIntelligenceProvider:
    return AzureDocumentIntelligenceProvider(
        endpoint="https://example.test",
        key="test-key",
        max_concurrency=limit,
        timeout_seconds=1,
        poll_interval=0,
        max_polls=1,
    )


async def test_providers_share_one_limiter_per_worker():
    first, second = _provider(2), _provider(2)
    assert first.limiter is second.limiter
    assert first.limiter is shared_ocr_limiter(2)
    # A different configured limit gets its own limiter.
    assert _provider(3).limiter is not first.limiter


async def test_concurrent_requests_respect_configured_limit(tmp_path: Path, monkeypatch):
    active = 0
    peak = 0

    async def fake_analyze(self, path, content_type, url, headers):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.05)
            return OcrOutput(text="ok", provider="azure", confidence=1.0)
        finally:
            active -= 1

    monkeypatch.setattr(AzureDocumentIntelligenceProvider, "_analyze", fake_analyze)
    upload = tmp_path / "page.png"
    upload.write_bytes(b"not-a-real-image")

    # Six separate provider instances, as built once per OCR request. They must
    # still share the process-wide semaphore, so only two run at once.
    providers = [_provider(2) for _ in range(6)]
    results = await asyncio.gather(
        *(provider.extract(upload, "image/png") for provider in providers)
    )

    assert len(results) == 6
    assert peak == 2
