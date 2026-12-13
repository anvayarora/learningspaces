from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.errors import ProviderUnavailable
from app.services.ocr import (
    AzureDocumentIntelligenceProvider,
    MockOcrProvider,
    build_ocr_provider,
)


async def test_mock_ocr_is_labelled_as_mock(tmp_path):
    path = tmp_path / "scan.png"
    path.write_bytes(b"not really a png")
    output = await MockOcrProvider().extract(path, "image/png")
    assert output.provider == "mock"
    assert "MOCK OCR" in output.text
    assert "not a transcription" in output.text
    assert output.confidence == 0.0


def test_provider_selection_keeps_azure_disabled_by_default():
    assert isinstance(build_ocr_provider(Settings(ocr_provider="mock")), MockOcrProvider)
    with pytest.raises(ProviderUnavailable):
        build_ocr_provider(Settings(ocr_provider="azure"))

    enabled = build_ocr_provider(Settings(ocr_provider="azure", ocr_azure_enabled=True))
    assert isinstance(enabled, AzureDocumentIntelligenceProvider)


async def test_azure_without_credentials_is_unavailable(tmp_path):
    provider = AzureDocumentIntelligenceProvider(endpoint=None, key=None)
    with pytest.raises(ProviderUnavailable):
        await provider.extract(tmp_path / "scan.png", "image/png")


async def test_azure_rejects_a_file_above_the_memory_limit(tmp_path):
    path = tmp_path / "scan.png"
    path.write_bytes(b"x" * 2048)
    provider = AzureDocumentIntelligenceProvider(
        endpoint="https://example.test", key="key", max_file_bytes=1024
    )
    with pytest.raises(ProviderUnavailable):
        await provider.extract(path, "image/png")


def test_azure_parses_lines_and_confidence():
    body = {
        "analyzeResult": {
            "pages": [
                {
                    "lines": [
                        {
                            "content": "Present perfect",
                            "words": [{"confidence": 0.9}, {"confidence": 0.8}],
                        }
                    ]
                }
            ]
        }
    }
    output = AzureDocumentIntelligenceProvider._parse(body)
    assert output.text == "Present perfect"
    assert output.confidence == 0.85
