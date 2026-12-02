from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.ai.orchestrator import ai_orchestrator
from app.database import get_db, get_session_factory
from app.models import User, ReadingAnnotation
from app.schemas.reading import (
    ReadingAskRequest,
    ReadingAnnotationCreate,
    ReadingAnnotationResponse,
    ReadingChatMessageResponse,
)
from app.services.reading_service import ReadingService
from app.utils.security import get_current_user
from app.utils.sse import stream_events


def get_reading_service(db: Session = Depends(get_db)) -> ReadingService:
    return ReadingService(db)


router = APIRouter()


@router.post("/{document_id}/ask/stream")
async def reading_ask_stream(
    document_id: UUID,
    data: ReadingAskRequest,
    current_user: User = Depends(get_current_user),
    session_factory=Depends(get_session_factory),
):
    """Ask a question about ONE document; the answer comes piece by piece
    (server-sent events): `status` {text} while scanned pages / figures /
    parts are read, `figure` {figure_note} when a figure was looked at,
    `delta` {text}, then `done` {answer, sources, figure_note, kind, pages} -
    or `error` {message}. A "summarize" request (or "summarize pages X-Y")
    is answered by the summarization engine (`kind="summary"`).

    Once the answer is complete the question and the answer are saved to the
    document's Q&A history (a summary also to the notes panel); a failed
    answer saves nothing."""
    user_id = current_user.id

    async def work(emit) -> None:
        # Its own DB session: the request's one is closed before a streamed
        # body runs.
        db = session_factory()
        try:
            service = ReadingService(db)
            user = db.get(User, user_id)
            document = service.ready_document(document_id, user_id)

            async def on_status(text: str) -> None:
                await emit("status", {"text": text})

            rng = await service.summary_range(document, data)
            figure_note = None
            # G 3.1: this range was summarized before -> that summary, at once
            reused = service.cached_summary(document, user_id, rng, data.question) if rng is not None else None
            if reused is not None:
                prepared = None
            elif rng is not None:
                await on_status(f"Đang tóm tắt trang {rng[0]}–{rng[1]}…")
                prepared = await service.prepare_summary_answer(document, rng, on_status)
            else:
                prepared, figure_note = await service.prepare_ask(document, user, data, on_status)
                if figure_note:
                    await emit("figure", {"figure_note": figure_note})
            # Hand the DB connection back while the answer streams (Neon's
            # pooler can drop one held idle that long); the summary saved
            # below checks out a verified one. Every write so far is committed.
            db.rollback()
            pieces = []
            if reused is not None:
                pieces.append(reused)
                await emit("delta", {"text": reused})
            else:
                async for piece in ai_orchestrator.answer_stream(prepared):
                    pieces.append(piece)
                    await emit("delta", {"text": piece})
            answer = "".join(pieces)
            if rng is not None:
                result = service.save_summary(document_id, user, rng, answer, data.question, reused=reused is not None)
            else:
                sources = prepared.sources or []
                service.save_exchange(
                    document_id, user_id, data.question, answer, sources=sources, figure_note=figure_note,
                )
                result = {"answer": answer, "sources": sources, "figure_note": figure_note}
            await emit("done", result)
        finally:
            db.close()

    return stream_events(work)


@router.get("/{document_id}/annotations", response_model=List[ReadingAnnotationResponse])
def reading_list_annotations(
    document_id: UUID,
    current_user: User = Depends(get_current_user),
    service: ReadingService = Depends(get_reading_service),
):
    """All of the user's notes / highlights / summaries for a document,
    ordered by page then creation time."""
    return service.list_annotations(document_id, current_user)


@router.post(
    "/{document_id}/annotations",
    response_model=ReadingAnnotationResponse,
    status_code=status.HTTP_201_CREATED,
)
def reading_create_annotation(
    document_id: UUID,
    data: ReadingAnnotationCreate,
    current_user: User = Depends(get_current_user),
    service: ReadingService = Depends(get_reading_service),
):
    """Create a note or highlight pinned to a page of the document."""
    return service.create_annotation(document_id, current_user, data)


@router.delete(
    "/{document_id}/annotations/{annotation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reading_delete_annotation(
    document_id: UUID,
    annotation_id: UUID,
    current_user: User = Depends(get_current_user),
    service: ReadingService = Depends(get_reading_service),
):
    """Delete one of the user's annotations."""
    service.delete_annotation(document_id, annotation_id, current_user)
    return None


# ---------------------------------------------------------------------------
# Per-document Q&A history (its own table - NOT the Tutor conversations)
# ---------------------------------------------------------------------------

@router.get(
    "/{document_id}/chat-history",
    response_model=List[ReadingChatMessageResponse],
)
def reading_list_chat_history(
    document_id: UUID,
    current_user: User = Depends(get_current_user),
    service: ReadingService = Depends(get_reading_service),
):
    """The user's past Q&A for this document, oldest first."""
    return service.list_chat_history(document_id, current_user)
