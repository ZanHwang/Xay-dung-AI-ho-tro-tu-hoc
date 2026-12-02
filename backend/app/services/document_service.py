import asyncio
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import or_
from starlette.concurrency import run_in_threadpool
from app.config import settings
from app.models import Document, Subject, DocumentStatus, TopicLesson
from app.schemas.document import DocumentUpdate
from fastapi import HTTPException, status, UploadFile
from app.services.storage import storage, document_key, document_prefix, figure_key, run_cache_key
from app.ai.document_processor import PdfFile, chunk_document, strip_repeated_lines
from app.ai.errors import AIAccountError
from app.ai.figures import scanned_page_figure
from app.ai.qdrant_store import qdrant_store
from app.ai.vision import (
    CAPTION_PROMPT_VERSION, FIGURE_LINE, OCR_PROMPT_VERSION, OcrText, caption_figure, caption_setup, ocr_page,
)

log = logging.getLogger(__name__)

# Supported file types
# PDF only: page numbers, OCR, figures and page images (Lộ trình "Học") all
# come from the PDF pipeline - users convert Word/PowerPoint to PDF first.
ALLOWED_EXTENSIONS = {".pdf"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB

# Document ids with a `process_document` task currently running IN THIS
# PROCESS. Module-level (not per-request/per-instance) on purpose: it must
# survive across the many short-lived DocumentService/session instances
# created per request, and answer "is this document actually still being
# worked on" from the only place that can truly know - the live task itself
# (see process_document's try/finally below). Correctly empty right after a
# fresh process start (nothing could have been scheduled yet), which is
# exactly what makes DocumentService.recover_stuck_documents' "nothing in
# this process could possibly still own it" reasoning valid. Used to refuse
# "Xử lý lại" (reprocess_document) on a document that just happens to be
# slow, not actually stuck - without this, that click would silently start a
# second pipeline run racing the real one (duplicate AI calls, a confusing
# interleaving of status writes, and the Qdrant delete-then-reembed added
# for crash recovery could even delete the still-running run's own output).
_processing_document_ids: set[UUID] = set()

# A document still being processed writes `updated_at` after every page and
# figure (DocumentService._heartbeat), on whichever server runs it. One that is
# not ready/failed and has been silent this long is taken as stuck: "Xử lý
# lại" is allowed and startup recovery picks it up. Anything younger may still
# be running on another server sharing the database, so it is left alone. The
# frontend uses the same number (subject-documents.tsx, STUCK_AFTER_MS).
STUCK_AFTER = timedelta(minutes=5)

_FINISHED = (DocumentStatus.READY, DocumentStatus.FAILED)


def _silent_too_long(updated_at: Optional[datetime], now: Optional[datetime] = None) -> bool:
    """True when the last heartbeat is older than STUCK_AFTER (or unknown)."""
    if updated_at is None:
        return True
    return (now or datetime.utcnow()) - updated_at > STUCK_AFTER


async def read_document_bytes(document: Document) -> bytes:
    """The document's original PDF from shared storage (StorageError if missing)."""
    return await storage.get(document.file_path)


class _DocumentGone(Exception):
    """The document was deleted while it was being processed."""


class _UserFacingError(Exception):
    """A processing failure whose message is written for the user."""


def _user_message(exc: Exception) -> str:
    """What the user reads when processing fails (details go to the log)."""
    if isinstance(exc, _UserFacingError):
        return str(exc)
    return "Không xử lý được tài liệu do lỗi máy chủ hoặc dịch vụ AI. Bấm Xử lý lại để thử lần nữa."


async def _all(coros) -> list:
    """Run coroutines concurrently, results in order. When one fails, the
    others are cancelled (no more AI calls for a run that is over) and that
    error is raised."""
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


_PAGE_LABEL = re.compile(r"\[Trang (\d+)\]")


def _scanned_figure(chunk: str, figure_pages: set) -> Optional[str]:
    """The virtual figure ("page-NNN.png") of a chunk whose "[Hình: …]" line
    comes from a scanned page in `figure_pages`, else None."""
    at = chunk.find(FIGURE_LINE)
    if at < 0:
        return None
    labels = _PAGE_LABEL.findall(chunk[:at])
    if not labels:
        return None
    page_no = int(labels[-1])
    return scanned_page_figure(page_no) if page_no in figure_pages else None


class PdfResult:
    """What one PDF run produced, and how much of it the AI failed to read."""

    def __init__(self) -> None:
        self.chunks: List[str] = []
        self.figures: List[Optional[str]] = []  # parallel to chunks
        self.ocr_total = 0
        self.ocr_failed = 0
        # Scanned pages whose OCR stopped at the output cap: their text is
        # kept, but the end of the page may be missing.
        self.ocr_truncated = 0
        self.figure_total = 0
        self.figure_failed = 0

    def too_many_failed(self) -> bool:
        """More than half of the scanned pages could not be read."""
        return self.ocr_total > 0 and self.ocr_failed * 2 > self.ocr_total

    def problem(self) -> Optional[str]:
        """The notice shown on the document when something could not be read."""
        notices = []
        parts = []
        if self.ocr_failed:
            parts.append(f"{self.ocr_failed}/{self.ocr_total} trang scan")
        if self.figure_failed:
            parts.append(f"{self.figure_failed}/{self.figure_total} hình")
        if parts:
            notices.append(f"Không đọc được {' và '.join(parts)}. Bấm Xử lý lại để thử phần còn thiếu.")
        if self.ocr_truncated:
            notices.append(
                f"{self.ocr_truncated}/{self.ocr_total} trang scan quá dài, có thể thiếu phần cuối trang."
            )
        return " ".join(notices) or None


class RunCache:
    """Per-document results of the AI calls, kept next to the PDF in storage
    (`documents/{user}/{document}/cache.json`, removed with the document).

    OCR text per page and captions per picture (content hash). A rerun reads
    them instead of paying for the same calls again. Each part carries the
    version of the prompt that produced it: bump OCR_PROMPT_VERSION /
    CAPTION_PROMPT_VERSION (vision.py) and older results are read again.
    Saved every SAVE_EVERY new results and at the end of the run.
    """

    SAVE_EVERY = 5

    def __init__(self, user_id: UUID, document_id: UUID, data: Optional[dict] = None) -> None:
        self.key = run_cache_key(user_id, document_id)
        data = data or {}
        same_ocr = data.get("ocr_version") == OCR_PROMPT_VERSION
        self._ocr: Dict[str, str] = data.get("ocr", {}) if same_ocr else {}
        # Pages whose OCR hit the output cap (kept so a rerun, which reuses the
        # text, still reports them).
        self._truncated: set = set(data.get("ocr_truncated", [])) if same_ocr else set()
        self._captions: Dict[str, str] = (
            data.get("captions", {}) if data.get("caption_version") == CAPTION_PROMPT_VERSION else {}
        )
        self._unsaved = 0

    @classmethod
    async def load(cls, user_id: UUID, document_id: UUID) -> "RunCache":
        raw = await storage.try_get(run_cache_key(user_id, document_id))
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = None
        return cls(user_id, document_id, data if isinstance(data, dict) else None)

    def ocr(self, page_no: int) -> Optional[OcrText]:
        text = self._ocr.get(str(page_no))
        if text is None:
            return None
        return OcrText(text, truncated=str(page_no) in self._truncated)

    def caption(self, digest: str) -> Optional[str]:
        return self._captions.get(digest)

    async def set_ocr(self, page_no: int, text: str) -> None:
        self._ocr[str(page_no)] = str(text)
        if getattr(text, "truncated", False):
            self._truncated.add(str(page_no))
        else:
            self._truncated.discard(str(page_no))
        await self._changed()

    async def set_caption(self, digest: str, caption: str) -> None:
        self._captions[digest] = caption
        await self._changed()

    async def _changed(self) -> None:
        self._unsaved += 1
        if self._unsaved >= self.SAVE_EVERY:
            await self.save()

    async def save(self) -> None:
        """Best-effort: a failed save only means a rerun pays again."""
        if not self._unsaved:
            return
        self._unsaved = 0
        body = json.dumps({
            "ocr_version": OCR_PROMPT_VERSION, "ocr": self._ocr, "ocr_truncated": sorted(self._truncated),
            "caption_version": CAPTION_PROMPT_VERSION, "captions": self._captions,
        }, ensure_ascii=False).encode("utf-8")
        try:
            await storage.put(self.key, body, "application/json")
        except Exception:
            log.exception("Could not save the run cache %s", self.key)


class SharedCache:
    """G 1.3: OCR text and figure captions shared by EVERY user, keyed by a
    hash of the page / picture itself (`shared/...` in storage). Two people
    uploading the same textbook pay for each page once. Nothing leaks: only
    someone who has exactly that page or picture can reach its text. The key
    holds the prompt version and the model (and detail), so a change of
    either reads again instead of reusing. Best-effort both ways: a failed
    read or write only means the AI is called."""

    @staticmethod
    def _ocr_key(png: bytes) -> str:
        return f"shared/ocr/v{OCR_PROMPT_VERSION}-{settings.ocr_model}/{hashlib.sha256(png).hexdigest()}.json"

    @staticmethod
    def _caption_key(digest: str) -> str:
        safe = re.sub(r"[^0-9A-Za-z_-]", "", digest)[:128]
        return f"shared/caption/v{CAPTION_PROMPT_VERSION}-{re.sub(r'[^0-9A-Za-z._-]', '', caption_setup())}/{safe}.txt"

    @classmethod
    async def ocr(cls, png: bytes) -> Optional[OcrText]:
        try:
            raw = await storage.try_get(cls._ocr_key(png))
            if raw:
                data = json.loads(raw)
                return OcrText(data["text"], truncated=bool(data.get("truncated")))
        except Exception:
            log.warning("Shared OCR cache unreadable", exc_info=True)
        return None

    @classmethod
    async def set_ocr(cls, png: bytes, text: OcrText) -> None:
        body = json.dumps({"text": str(text), "truncated": bool(getattr(text, "truncated", False))}, ensure_ascii=False)
        try:
            await storage.put(cls._ocr_key(png), body.encode("utf-8"), "application/json")
        except Exception:
            log.warning("Shared OCR cache not written", exc_info=True)

    @classmethod
    async def caption(cls, digest: str) -> Optional[str]:
        try:
            raw = await storage.try_get(cls._caption_key(digest))
            return raw.decode("utf-8") if raw else None
        except Exception:
            log.warning("Shared caption cache unreadable", exc_info=True)
            return None

    @classmethod
    async def set_caption(cls, digest: str, caption: str) -> None:
        try:
            await storage.put(cls._caption_key(digest), caption.encode("utf-8"), "text/plain; charset=utf-8")
        except Exception:
            log.warning("Shared caption cache not written", exc_info=True)


class DocumentService:
    def __init__(self, db: Session):
        self.db = db

    def _validate_file(self, file: UploadFile) -> str:
        """Validate uploaded file."""
        # Check file extension
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chỉ hỗ trợ file PDF. Hãy chuyển file Word/PowerPoint sang PDF trước khi tải lên."
            )
        return ext

    def get_documents_by_user(
        self, user_id: UUID, subject_id: Optional[UUID] = None,
        status_filter: Optional[DocumentStatus] = None,
        limit: int = 50, offset: int = 0
    ) -> tuple[List[Document], int]:
        """Get all documents for a user."""
        query = self.db.query(Document).filter(Document.user_id == user_id)

        if subject_id:
            query = query.filter(Document.subject_id == subject_id)
        if status_filter:
            query = query.filter(Document.status == status_filter)

        total = query.count()
        documents = query.order_by(Document.created_at.desc()).offset(offset).limit(limit).all()
        return documents, total

    def get_document_by_id(self, document_id: UUID, user_id: UUID) -> Optional[Document]:
        """Get a document by ID, ensuring user ownership."""
        return (
            self.db.query(Document)
            .filter(Document.id == document_id, Document.user_id == user_id)
            .first()
        )

    async def upload_document(
        self, user_id: UUID, file: UploadFile, subject_id: Optional[UUID] = None
    ) -> Document:
        """Upload a new document."""
        # Validate file
        ext = self._validate_file(file)

        # Refuse an oversized file BEFORE reading it into memory (the server
        # has 512 MB): by its known size, and in any case read at most one
        # byte past the limit.
        if file.size is not None and file.size > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File quá lớn. Tối đa {MAX_FILE_SIZE // (1024*1024)}MB."
            )
        content = await file.read(MAX_FILE_SIZE + 1)
        file_size = len(content)

        if file_size > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File quá lớn. Tối đa {MAX_FILE_SIZE // (1024*1024)}MB."
            )
        existing = (
            self.db.query(Document)
            .filter(
                Document.user_id == user_id,
                Document.subject_id == subject_id,
                Document.filename == file.filename,
                Document.file_size == file_size,
            )
            .first()
        )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"File \"{file.filename}\" đã tồn tại trong môn học này."
            )
        # Verify subject ownership if provided
        if subject_id:
            subject = (
                self.db.query(Subject)
                .filter(Subject.id == subject_id, Subject.user_id == user_id)
                .first()
            )
            if not subject:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Không tìm thấy môn học."
                )

        # Shared storage (R2, or the local folder before R2 is configured);
        # file_path holds the storage key, not a path on this machine.
        document_id = uuid.uuid4()
        key = document_key(user_id, document_id)
        await storage.put(key, content, "application/pdf")

        # Create document record
        document = Document(
            id=document_id,
            user_id=user_id,
            subject_id=subject_id,
            filename=file.filename,
            file_path=key,
            file_type=ext[1:],  # Remove dot
            file_size=file_size,
            status=DocumentStatus.UPLOADED
        )
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)

        # The RAG pipeline (extract -> chunk -> embed -> Qdrant) runs in the
        # background so the upload response returns quickly. The document stays
        # in "uploaded" state while that happens; poll /documents/{id}/status.
        # See `process_document` below.

        return document

    async def process_document(self, document_id: UUID, user_id: UUID) -> None:
        """Run the RAG pipeline for a document, on a background task.

        Intended to be scheduled with `spawn` (app/utils/background.py) so the
        upload / reprocess endpoints return immediately. Every DB touchpoint
        goes through its own short-lived session (`_set_status`, `_heartbeat`)
        - no session is held open across the slow steps in between (OCR /
        figure captioning / embedding, all external AI calls that can run
        long). Holding one session open for the whole pipeline used to let
        Neon close the idle connection mid-wait, surfacing as "server closed
        the connection unexpectedly" on the next commit.
        Pipeline errors are recorded on the document (status=failed) and never
        re-raised - a failed background task should not crash the worker.

        For PDFs the pipeline is (see _process_pdf):
          1. text layer per page (PyMuPDF),
          2. OCR scan-only pages with the vision model,
          3. detect embedded figures (each picture once), save and caption them,
          4. chunk + embed text chunks and figure-caption chunks into Qdrant.
        A document deleted while this runs stops it at the next page, and
        whatever it stored meanwhile is removed (_DocumentGone).
        """
        if document_id in _processing_document_ids:
            # Another task for this exact document is already live in this
            # process (reprocess_document refuses to even schedule this while
            # that's true - this is a hard backstop regardless of caller).
            return

        info = self._set_status(document_id, user_id, DocumentStatus.EXTRACTING)
        if info is None:
            return

        _processing_document_ids.add(document_id)
        try:
            data = await storage.get(info["file_path"])
            result = await self._process_pdf(document_id, user_id, data)

            if result.too_many_failed():
                # Most scanned pages could not be read: not usable. What was
                # read is kept in the run cache, so "Xử lý lại" only redoes
                # the rest.
                await qdrant_store.delete_document(document_id, info["user_id"])
                self._set_status(document_id, user_id, DocumentStatus.FAILED, error_message=result.problem())
                return

            if not result.chunks:
                self._set_status(
                    document_id, user_id, DocumentStatus.READY,
                    error_message="Không trích xuất được nội dung (tài liệu có thể chỉ là ảnh).",
                )
                return

            if self._set_status(document_id, user_id, DocumentStatus.EMBEDDING) is None:
                raise _DocumentGone()
            # Re-embedding always starts from a clean slate: store_chunks()
            # inserts with fresh point ids, so an earlier attempt's chunks
            # (a crash right after storing, a "Xử lý lại") would otherwise
            # stay in Qdrant duplicated alongside the new ones.
            await qdrant_store.delete_document(document_id, info["user_id"])
            await qdrant_store.store_chunks(
                document_id=document_id,
                user_id=info["user_id"],
                document_name=info["filename"],
                chunks=result.chunks,
                figures=result.figures,
            )
            # Deleted while the vectors were being stored? Then they are
            # orphans the chat could still cite: remove them.
            if self._set_status(document_id, user_id, DocumentStatus.READY, error_message=result.problem(), clear_error=not result.problem()) is None:
                raise _DocumentGone()

            # Best-effort: detect THIS document's own topics (used by the
            # "Tạo Quiz" chips and Lộ trình). Never marks the document failed;
            # backfill_document_topics_in_background swallows its errors and
            # keeps other callers from starting a second run meanwhile.
            if info["subject_id"]:
                from app.services.quiz_service import backfill_document_topics_in_background
                await backfill_document_topics_in_background(document_id, info["user_id"])
        except _DocumentGone:
            await self._remove_leftovers(document_id, info["user_id"])
        except AIAccountError as exc:
            self._fail(document_id, user_id, str(exc))
        except Exception as exc:
            log.exception("Processing document %s failed", document_id)
            self._fail(document_id, user_id, _user_message(exc))
        finally:
            _processing_document_ids.discard(document_id)

    def _fail(self, document_id: UUID, user_id: UUID, message: str) -> None:
        try:
            self._set_status(document_id, user_id, DocumentStatus.FAILED, error_message=message)
        except Exception:
            log.exception("Could not mark document %s failed", document_id)

    @staticmethod
    async def _remove_leftovers(document_id: UUID, user_id: UUID) -> None:
        """The document was deleted mid-run: drop what this run stored after
        the delete already cleaned up (vectors, figures, the run cache)."""
        try:
            await qdrant_store.delete_document(document_id, user_id)
        except Exception:
            log.exception("Could not remove vectors of deleted document %s", document_id)
        try:
            await storage.delete_prefix(document_prefix(user_id, document_id))
        except Exception:
            log.exception("Could not remove files of deleted document %s", document_id)

    @staticmethod
    def _heartbeat(document_id: UUID) -> bool:
        """Mark the document as still being worked on (see STUCK_AFTER).
        Returns False once the document no longer exists (deleted).

        Sets `updated_at` directly: writing the same status again would not
        touch the row at all. Best-effort - a failed write must never stop the
        pipeline, so it then answers True. (Every status change in
        `_set_status` also moves it.)"""
        from app.database import SessionLocal
        try:
            with SessionLocal() as s:
                updated = s.query(Document).filter(Document.id == document_id).update(
                    {Document.updated_at: datetime.utcnow()}, synchronize_session=False,
                )
                s.commit()
                return updated > 0
        except Exception:
            return True

    async def _still_there(self, document_id: UUID) -> None:
        """Heartbeat from a worker thread (a DB round trip must not hold up the
        event loop); raises _DocumentGone when the document was deleted."""
        if not await run_in_threadpool(self._heartbeat, document_id):
            raise _DocumentGone()

    def _set_status(
        self, document_id: UUID, user_id: UUID, status_value: DocumentStatus,
        *, error_message: Optional[str] = None, clear_error: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Update a document's status through its own short-lived session,
        and return the plain columns the pipeline needs next (never an ORM
        instance tied to the session that's about to close). Keeping each DB
        touchpoint this short is what lets `pool_pre_ping` actually do its
        job - every call here checks out a fresh connection from the pool,
        instead of reusing one held open across the slow AI calls between
        touchpoints.
        """
        from app.database import SessionLocal
        with SessionLocal() as s:
            doc = (
                s.query(Document)
                .filter(Document.id == document_id, Document.user_id == user_id)
                .first()
            )
            if not doc:
                return None
            doc.status = status_value
            if clear_error:
                doc.error_message = None
            elif error_message is not None:
                doc.error_message = error_message
            s.commit()
            return {
                "file_path": doc.file_path,
                "file_type": doc.file_type,
                "filename": doc.filename,
                "user_id": doc.user_id,
                "subject_id": doc.subject_id,
            }

    # ------------------------------------------------------------------
    # PDF pipeline: OCR of scan-only pages + caption of embedded figures
    # ------------------------------------------------------------------

    async def _process_pdf(self, document_id: UUID, user_id: UUID, data: bytes) -> "PdfResult":
        """Chunks (and their figure filenames) for one PDF.

        Text pages become ordinary chunks; scanned pages are OCR'd (their
        figures described inline as "[Hình: …]" lines - a chunk with one
        carries the virtual figure "page-NNN.png", rendered from the PDF on
        request, see app/ai/figures.load_figure); each embedded figure on the
        other pages - each picture once - becomes a "Mô tả hình" chunk that
        carries the filename of its stored image (storage.figure_key).

        The PDF is opened once; PyMuPDF work runs in worker threads so the
        server keeps answering other people meanwhile. Up to
        settings.vision_concurrency AI calls run at once. Every result is kept
        in the run cache (RunCache), so a rerun - "Xử lý lại", or recovery
        after a restart - only calls the AI for what is still missing.
        """
        try:
            pdf = await run_in_threadpool(PdfFile, data)
        except ValueError:
            raise _UserFacingError("File PDF bị hỏng hoặc không đọc được.")
        cache = await RunCache.load(user_id, document_id)
        try:
            return await self._read_pdf(document_id, user_id, pdf, cache)
        finally:
            # Also when the run stops early (quota gone, a crash): what was
            # read so far is kept for the next run. (A deleted document's
            # folder is removed again afterwards, cache included.)
            await cache.save()
            await run_in_threadpool(pdf.close)

    async def _read_pdf(self, document_id: UUID, user_id: UUID, pdf: PdfFile, cache: "RunCache") -> "PdfResult":
        pages = await run_in_threadpool(pdf.pages)
        limit = asyncio.Semaphore(max(1, settings.vision_concurrency))
        result = PdfResult()

        # 1. OCR of scanned pages: no text layer at all, or a thin one on a
        # page that is mostly one picture (a scanner's stamped page number or
        # header). A thin-text slide is not OCR'd - its figures are captioned.
        thin = {page_no: text for page_no, text, needs_ocr in pages if needs_ocr}
        scanned = [
            page_no for page_no, text in thin.items()
            if await run_in_threadpool(pdf.is_scan, page_no, text)
        ]
        if scanned:
            if self._set_status(document_id, user_id, DocumentStatus.OCR_PROCESSING) is None:
                raise _DocumentGone()

        async def read_page(page_no: int) -> Optional[str]:
            known = cache.ocr(page_no)
            if known is not None:
                return known
            # The slot is held through the heartbeat: once the document is
            # deleted, at most `limit` calls were already on their way.
            async with limit:
                png = await run_in_threadpool(pdf.render, page_no)
                if not png:
                    return None
                text = await SharedCache.ocr(png)
                shared = text is not None
                if text is None:
                    text = await ocr_page(png)
                # Kept before anything else can stop this run: it is paid for.
                if text is not None:
                    await cache.set_ocr(page_no, text)
                    if not shared:
                        await SharedCache.set_ocr(png, text)
                await self._still_there(document_id)
            return text

        # 2. Embedded figures on the other pages, each picture once.
        found = await run_in_threadpool(pdf.figures, set(scanned))

        async def describe(index: int, info: Dict[str, Any]) -> Optional[Tuple[str, str, bool]]:
            async with limit:
                image = await run_in_threadpool(pdf.figure_png, info)
                if not image:
                    return None
                filename = f"{index:03d}.png"
                await storage.put(figure_key(user_id, document_id, filename), image, "image/png")
                caption = cache.caption(info["digest"])
                if caption is None:
                    caption = await SharedCache.caption(info["digest"])
                    shared = caption is not None
                    if caption is None:
                        caption = await caption_figure(image, "image/png")
                    if caption is not None:
                        await cache.set_caption(info["digest"], caption)
                        if not shared:
                            await SharedCache.set_caption(info["digest"], caption)
                    await self._still_there(document_id)
            ok = caption is not None
            text = caption if ok else f"Hình trên trang {info['page']} (không mô tả được)."
            return f"[Trang {info['page']}]\n[Mô tả hình {index + 1}]\n{text}", filename, ok

        # G 1.5: OCR and figure captions share the slots and run at once.
        async def read_all() -> list:
            return await _all(read_page(p) for p in scanned)

        async def describe_all() -> list:
            return await _all(describe(i, info) for i, info in enumerate(found))

        read, described = await _all([read_all(), describe_all()])
        ocr_texts = dict(zip(scanned, read))
        result.ocr_total = len(scanned)
        result.ocr_failed = sum(1 for text in ocr_texts.values() if text is None)
        result.ocr_truncated = sum(1 for text in ocr_texts.values() if getattr(text, "truncated", False))

        page_texts: List[Tuple[int, str]] = []
        figure_pages = set()
        for page_no, text, _ in pages:
            ocr_text = ocr_texts.get(page_no)
            if ocr_text:
                # A scanned page: the OCR text (it includes whatever the
                # thin text layer had).
                page_texts.append((page_no, str(ocr_text)))
                if FIGURE_LINE in ocr_text:
                    figure_pages.add(page_no)
            elif text:
                # A text page - or a scanned one whose OCR failed: its thin
                # text layer is better than nothing (still counted as failed).
                page_texts.append((page_no, text))
        # G 1.4: running headers / footers out before chunking.
        page_texts = await run_in_threadpool(strip_repeated_lines, page_texts)
        joined = "\n\n".join(f"[Trang {page_no}]\n{text}" for page_no, text in page_texts if text)
        result.chunks = await run_in_threadpool(chunk_document, joined)
        result.figures = [_scanned_figure(chunk, figure_pages) for chunk in result.chunks]

        for item in described:
            if item is None:
                continue
            chunk, filename, ok = item
            result.chunks.append(chunk)
            # Store only the filename: the figures endpoint resolves it under
            # the document's own figure key prefix.
            result.figures.append(filename)
            result.figure_total += 1
            result.figure_failed += 0 if ok else 1
        return result

    def update_document(
        self, document_id: UUID, user_id: UUID, data: DocumentUpdate
    ) -> Document:
        """Update document (e.g., change subject)."""
        document = self.get_document_by_id(document_id, user_id)
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài liệu."
            )

        # Verify subject ownership if changing
        if data.subject_id:
            subject = (
                self.db.query(Subject)
                .filter(Subject.id == data.subject_id, Subject.user_id == user_id)
                .first()
            )
            if not subject:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Không tìm thấy môn học."
                )
            document.subject_id = data.subject_id

        self.db.commit()
        self.db.refresh(document)
        return document

    async def delete_document_async(self, document_id: UUID, user_id: UUID) -> bool:
        """Delete a document, its file, and its stored vectors in Qdrant."""
        document = self.get_document_by_id(document_id, user_id)
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài liệu."
            )

        await self.purge_storage(document)
        self.db.delete(document)
        self.db.commit()
        return True

    async def purge_storage(self, document: Document) -> None:
        """Remove everything a document owns outside the DB row: its Qdrant
        vectors, and its original PDF + extracted figures in storage (all
        under one key prefix)."""
        # Vectors first so the chat can never cite a deleted document.
        try:
            await qdrant_store.delete_document(document.id, document.user_id)
        except Exception:
            # Qdrant is unavailable: still remove the file/figures, leaving the
            # orphaned vectors (they are owned per user and harmless).
            pass
        await storage.delete_prefix(document_prefix(document.user_id, document.id))

    def get_document_status(self, document_id: UUID, user_id: UUID) -> dict:
        """Get processing status of a document."""
        document = self.get_document_by_id(document_id, user_id)
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài liệu."
            )

        return {
            "id": document.id,
            "status": document.status,
            "error_message": document.error_message
        }

    def reprocess_document(self, document_id: UUID, user_id: UUID) -> Document:
        """Re-process a document (reset status and schedule the pipeline).

        Refuses while a `process_document` task for this exact document is
        still genuinely running in this process - a document can show as
        "stuck" in the UI just because it is legitimately slow (e.g. a big
        scanned PDF needing OCR), not actually orphaned; without this check,
        clicking "Xử lý lại" on one of those would start a second pipeline
        run racing the real one instead of safely declining. Also refuses an
        unfinished document whose heartbeat is younger than STUCK_AFTER: it
        may be running on another server sharing the database.
        """
        document = self.get_document_by_id(document_id, user_id)
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tài liệu."
            )
        if document_id in _processing_document_ids or (
            document.status not in _FINISHED and not _silent_too_long(document.updated_at)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Tài liệu này vẫn đang được xử lý — chưa thật sự kẹt, vui lòng đợi thêm.",
            )

        document.status = DocumentStatus.UPLOADED
        document.error_message = None
        # Its "Học" lessons were written from the old content: written again
        # from the new one the next time each is opened.
        self.db.query(TopicLesson).filter(TopicLesson.document_id == document_id).delete(synchronize_session=False)
        self.db.commit()
        self.db.refresh(document)

        # The caller (router) schedules `process_document` as a background task.

        return document


async def recover_stuck_documents() -> int:
    """Startup recovery for documents orphaned by a server restart.

    `process_document` (above) runs as a background task (`spawn`) with no
    persistence across process restarts (see its docstring) - if the process
    dies or reloads mid-pipeline, the task is gone with no trace: the
    document is left in a non-terminal status (uploaded/extracting/
    ocr_processing/chunking/embedding) forever, with no error ever recorded,
    since the exception handler that would set it to FAILED never runs
    either.

    Called once from a FastAPI startup event (see main.py), on EVERY server
    sharing the database (the web server, a dev machine on --reload, a
    teammate's machine). So only documents silent for STUCK_AFTER are reset
    and re-queued: a younger one may still be processed by another server,
    or was cut off moments ago by a dev reload - that one shows "Xử lý lại"
    once it is old enough instead of being re-run on every restart.
    Returns how many documents were re-queued.
    """
    from app.database import SessionLocal
    from app.utils.background import spawn

    with SessionLocal() as db:
        stuck_ids = [
            (row.id, row.user_id)
            for row in db.query(Document.id, Document.user_id)
            .filter(
                Document.status.notin_(list(_FINISHED)),
                or_(Document.updated_at.is_(None), Document.updated_at < datetime.utcnow() - STUCK_AFTER),
            )
            .all()
        ]
        for document_id, _ in stuck_ids:
            doc = db.query(Document).filter(Document.id == document_id).first()
            if doc:
                doc.status = DocumentStatus.UPLOADED
                doc.error_message = None
        db.commit()

    for document_id, user_id in stuck_ids:
        # process_document opens its own short-lived sessions; no request session needed.
        spawn(DocumentService(None).process_document(document_id, user_id))

    return len(stuck_ids)
