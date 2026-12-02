"""grading_eval/doc_cost.py: the document-cost tool, without real AI calls.

OpenAI answers come from httpx.MockTransport; everything the tool replaces
globally is set through monkeypatch so it is put back after each test."""
import asyncio
import json

import httpx
import pytest

from app.ai import embedding as embedding_module
from app.ai import vision
from app.ai.embedding import EmbeddingProvider
from app.config import settings
from app.services import document_service, storage as storage_module
from app.services.document_service import DocumentService
from grading_eval import doc_cost, run_typed
from tests.test_pdf_pipeline import scanned_pdf, scanned_with_stamp, short_slides

REAL_EMBED = EmbeddingProvider.embed  # conftest blocks it in every test


def _openai(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if request.url.path.endswith("/embeddings"):
        return httpx.Response(200, json={
            "data": [{"index": i, "embedding": [0.0] * 4} for i in range(len(body["input"]))],
            "usage": {"prompt_tokens": 100 * len(body["input"]), "total_tokens": 100 * len(body["input"])},
        })
    return httpx.Response(200, json={
        "choices": [{"message": {"content": "chữ đọc được của trang"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 300},
    })


class _MockHttpx:
    """httpx for app.ai.embedding with the mock transport."""

    def AsyncClient(self, *args, **kwargs):  # noqa: N802
        return httpx.AsyncClient(*args, transport=httpx.MockTransport(_openai), **kwargs)

    def __getattr__(self, name):
        return getattr(httpx, name)


@pytest.fixture
def tool(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    monkeypatch.setattr(EmbeddingProvider, "embed", REAL_EMBED)
    monkeypatch.setattr(vision, "_http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_openai)))
    monkeypatch.setattr(embedding_module, "httpx", _MockHttpx())
    # what _install_recording / _isolate replace, put back after the test
    for owner, name in [(document_service, "ocr_page"), (document_service, "caption_figure"),
                        (DocumentService, "_still_there"), (DocumentService, "_set_status"),
                        (storage_module.storage, "_backend")]:
        monkeypatch.setattr(owner, name, getattr(owner, name))
    monkeypatch.setattr(run_typed, "CALLS", [])
    monkeypatch.setattr(doc_cost, "CALLS", run_typed.CALLS)
    doc_cost._install_recording()
    doc_cost._isolate(tmp_path)
    return tmp_path


def test_estimate_counts_scans_and_figures_without_calling_the_ai():
    assert doc_cost.classify(scanned_with_stamp(3))["scanned"] == 3
    slides = doc_cost.classify(short_slides(4))
    assert slides["scanned"] == 0 and slides["figures"] == 4 and slides["pages"] == 4


def test_a_run_records_each_step_and_prices_it(tool, tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(scanned_pdf(3))

    row = asyncio.run(doc_cost.process_once(pdf, 1))

    assert row["scanned"] == 3 and row["chunks"] > 0 and row["notice"] is None
    stages = run_typed.cost_by_stage(doc_cost.CALLS)
    assert stages["ocr-trang"]["calls"] == 3
    assert stages["embedding"]["calls"] == 1 and stages["embedding"]["in"] > 0
    assert settings.openai_embedding_model in run_typed.PRICES  # priced, not counted as free
    assert all(c["tag"] == "scan.pdf#1" for c in doc_cost.CALLS)
    text = doc_cost.report({"when": "x", "repeats": 1, "cost_usd": run_typed.cost(doc_cost.CALLS),
                            "models": {"ocr": "gpt-4o", "caption": "gpt-4o-mini", "embedding": "e"},
                            "rows": [row], "calls": doc_cost.CALLS})
    assert "| scan.pdf | 3 | 3 | 0 |" in text and "OCR trang scan" in text and "Embedding" in text


def test_a_run_writes_only_to_the_temporary_folder(tool, tmp_path):
    pdf = tmp_path / "slides.pdf"
    pdf.write_bytes(short_slides(2))

    asyncio.run(doc_cost.process_once(pdf, 1))

    assert isinstance(storage_module.storage.backend, storage_module.LocalStorage)
    assert storage_module.storage.backend.root == tmp_path.resolve()
    assert list(tmp_path.rglob("figures/*.png"))  # the figures it cut went there


def test_the_shared_chat_connection_is_left_alone(tool):
    # only app.ai.embedding sees the recording httpx; the real module is unchanged
    assert isinstance(httpx.AsyncClient, type) and httpx.AsyncClient.__module__.startswith("httpx")
    assert isinstance(embedding_module.httpx, doc_cost._HttpxForEmbedding)
