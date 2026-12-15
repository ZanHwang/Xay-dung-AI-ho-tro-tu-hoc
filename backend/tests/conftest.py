"""Keep tests independent of the developer's database and AI credentials."""
import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.compiler import compiles

_test_dir = tempfile.TemporaryDirectory(prefix="tuhoc-tests-")
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(_test_dir.name) / "startup.db").as_posix()
os.environ["SECRET_KEY"] = "isolated-tests-only"
os.environ["QDRANT_URL"] = "http://127.0.0.1:6333"
for key in ("OPENAI_API_KEY", "QDRANT_API_KEY"):
    os.environ[key] = ""


# Postgres-only UUID columns otherwise fail to compile against the SQLite
# test database with sqlalchemy.exc.CompileError (the long-standing "18
# errors" baseline) - teach the compiler to emit a plain CHAR(32) for it.
@compiles(UUID, "sqlite")
def sqlite_uuid(element, compiler, **kwargs):
    return "CHAR(32)"


def pytest_sessionfinish(session, exitstatus):
    from app.database import engine
    engine.dispose()
    _test_dir.cleanup()


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path):
    """Every test gets its own empty local storage - never R2 or the dev folder."""
    from app.services.storage import storage, LocalStorage
    storage._backend = LocalStorage(str(tmp_path / "storage"))
    storage._cache.clear()
    storage._cache_bytes = 0
    yield storage
    storage._backend = None
    storage._cache.clear()
    storage._cache_bytes = 0


@pytest.fixture(autouse=True)
def fresh_auth_limits():
    """Sign-in / sign-up limits count per process: start every test at zero."""
    from app.utils.rate_limit import auth_limiter
    auth_limiter.reset()
    yield auth_limiter
    auth_limiter.reset()


@pytest.fixture(autouse=True)
def no_external_ai(monkeypatch):
    """Tests must never fall through to a real AI call - mock explicitly."""
    from app.ai.llm import OpenAIProvider
    from app.ai.embedding import EmbeddingProvider

    async def blocked(*args, **kwargs):
        raise AssertionError("Tests must mock AI calls")

    monkeypatch.setattr(OpenAIProvider, "generate", blocked)
    monkeypatch.setattr(OpenAIProvider, "generate_stream", blocked)
    monkeypatch.setattr(EmbeddingProvider, "embed", blocked)

    # A follow-up embeds its two queries up front (G 2.1); tests mock the
    # search itself, so no vector is needed (None: the search embeds itself).
    from app.ai.rag import RAGPipeline

    async def no_vectors(texts):
        return [None] * len(texts)

    monkeypatch.setattr(RAGPipeline, "_embed_queries", staticmethod(no_vectors))


@pytest.fixture(autouse=True)
def inline_grading(monkeypatch):
    """Exam grading normally runs in the background; tests wait for it inside
    the request so a submission's answer already holds its result."""
    from app.services import exam_service
    monkeypatch.setattr(exam_service, "INLINE_GRADING", True)
    # One model reads each page (the cheaper-model-first cascade has its own
    # tests, test_exam_cascade.py), so call counts stay those of one reading.
    from app.config import settings
    monkeypatch.setattr(settings, "exam_read_model", "")
    # The one-look reading has its own tests (test_exam_sheet.py).
    monkeypatch.setattr(settings, "exam_sheet_model", "")
    exam_service._running.clear()
    from app.routers import exams
    monkeypatch.setattr(exams, "_tables_found", False)  # each test has its own database
