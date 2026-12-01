from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.ai.errors import AIAccountError, AIUnavailableError
from app.config import settings
from app.database import engine, Base

# Import routers here
from app.routers import (
    auth, subjects, conversations, documents, quizzes, progress, reading,
    path, essays, classes, exams,
)

# Create database tables. Tolerant: a transient DB outage (e.g. flaky
# DNS to the cloud DB) must not crash the process - requests that need the DB
# will surface a clear error instead.
#
# One-off ALTER/DROP migrations that used to run here (adding columns the
# current models already declare, dropping tables no model references anymore
# - weaknesses/progress/topics/user_progress/chapters/lessons/path_proposals)
# have all been applied to the project's own database already and were
# removed - create_all() alone builds the current schema correctly on a
# fresh database (e.g. a teammate's first run).
def _startup_db_setup() -> None:
    try:
        Base.metadata.create_all(
            bind=engine,
            tables=[table for table in Base.metadata.sorted_tables if not table.info.get("explicit_install")],
        )
    except Exception as exc:  # noqa: BLE001 - startup must stay alive
        import logging
        logging.getLogger(__name__).warning(
            "DB setup skipped at startup (will retry on first request): %s", exc
        )

_startup_db_setup()


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # Auto-recover documents orphaned by a server restart mid-pipeline - see
    # DocumentService.recover_stuck_documents for why this is needed and why
    # it is always safe to run on every boot.
    import logging
    # Qdrant collection + payload indexes, once per boot (searches no longer
    # check this every time). If Qdrant is down now, the first store/search
    # that finds the collection missing creates it (QdrantStore._with_collection).
    try:
        from app.ai.qdrant_store import qdrant_store
        await qdrant_store.ensure_collection()
    except Exception as exc:  # noqa: BLE001 - startup must stay alive
        logging.getLogger(__name__).warning("Qdrant collection check skipped at startup: %s", exc)
    try:
        from app.services.document_service import recover_stuck_documents
        count = await recover_stuck_documents()
        if count:
            logging.getLogger(__name__).info(
                "Re-queued %d stuck document(s) for processing on startup", count
            )
    except Exception as exc:  # noqa: BLE001 - startup must stay alive
        logging.getLogger(__name__).warning(
            "Stuck-document recovery skipped at startup: %s", exc
        )
    # Exam grading cut off by the restart is started again the same way
    # (exam_service.recover_interrupted_grading).
    try:
        from app.database import SessionLocal
        from app.services.exam_service import recover_interrupted_grading
        count = await recover_interrupted_grading(SessionLocal)
        if count:
            logging.getLogger(__name__).info("Grading %d interrupted exam submission(s) again", count)
    except Exception as exc:  # noqa: BLE001 - startup must stay alive (e.g. no exam tables yet)
        logging.getLogger(__name__).warning("Exam grading recovery skipped at startup: %s", exc)
    yield
    from app.ai.llm import close_http_client
    await close_http_client()


app = FastAPI(
    title="AI Tutor Backend",
    description="AI Gia Sư Hỗ Trợ Học Tập Tiếng Việt",
    version="1.0.0",
    lifespan=_lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AIAccountError)
@app.exception_handler(AIUnavailableError)
async def _ai_error(_request: Request, exc: Exception) -> JSONResponse:
    """Any AI call that could not be served - out of quota, bad key, still
    failing after retries - reaches the user as one clear sentence (503),
    never as a made-up answer or a bare 500."""
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/")
def root():
    return {"message": "AI Tutor API", "version": "1.0.0"}


@app.get("/health")
def health_check():
    """Render's liveness probe: the process answers, nothing else is touched
    (see app/utils/health.py)."""
    return {"status": "healthy"}


@app.get("/health/deep")
async def health_deep():
    """Database + Qdrant reachability, ok / error per part - for checking a deploy."""
    from app.utils.health import get_deep_health
    return await get_deep_health()


# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(subjects.router, prefix="/api/subjects", tags=["Subjects"])
# Learning path (lộ trình) is nested under subjects: /api/subjects/{id}/path/...
app.include_router(path.router, prefix="/api/subjects", tags=["Learning Path"])
app.include_router(conversations.router, prefix="/api/conversations", tags=["Conversations"])
app.include_router(documents.router, prefix="/api/documents", tags=["Documents"])
app.include_router(quizzes.router, prefix="/api/quizzes", tags=["Quizzes"])
app.include_router(progress.router, prefix="/api/progress", tags=["Progress"])
app.include_router(reading.router, prefix="/api/reading", tags=["Reading"])
app.include_router(essays.router, prefix="/api/essays", tags=["Essays"])
app.include_router(classes.router, prefix="/api/classes", tags=["Classes"])
app.include_router(exams.router, prefix="/api", tags=["Exam Grading"])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
