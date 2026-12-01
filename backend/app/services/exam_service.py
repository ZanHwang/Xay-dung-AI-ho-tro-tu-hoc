import asyncio
import logging
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.utils.background import spawn

from app.models import User
from app.models.exam import ExamFile, ExamSubmission
from app.schemas.exam import AnalysisOut, FileOut, PageReading, SubmissionOut, SubmissionSummary
from app.services.exam_grading import EXAM_OCR_VERSION, analyze_submission, recoverable_choice_marks
from app.config import settings
from app.services.exam_uploads import HANDWRITING_DISABLED_MESSAGE, ExamPage, ExamUpload, render_uploads
from app.services.storage import StorageError, exam_file_key, exam_submission_prefix, storage

log = logging.getLogger(__name__)

# Grading runs in the background (a dozen AI calls can take minutes). A run cut
# off by a server restart (deploy, Render's free plan sleeping or restarting)
# is started again: at boot for runs silent RESUME_AFTER (a younger one may
# still be running on another server sharing the database - a dev machine -
# so it is looked at again once it is that old), at most MAX_STARTS runs in all.
# A run silent GRADING_STALE is shown as failed whatever happened to it.
RESUME_AFTER = timedelta(minutes=5)
GRADING_STALE = timedelta(minutes=15)
MAX_STARTS = 3
GRADING_NOTE = "AI đang đọc và chấm bài…"
INTERRUPTED = "Việc chấm bị gián đoạn (máy chủ khởi động lại). Bấm “Chấm lại” để thử lần nữa."
SERVER_ERROR = "Chưa chấm được bài do lỗi máy chủ. Bấm “Chấm lại” để thử lần nữa."
# Submissions being graded by this process.
_running: set[UUID] = set()
# Tests grade inline (the request waits for the result) instead of spawning.
INLINE_GRADING = False


def grading_analysis(attempts: int = 1) -> str:
    return AnalysisOut(
        state="grading", reason=GRADING_NOTE, started_at=datetime.utcnow(), attempts=attempts,
    ).model_dump_json()


def shown_analysis(row: ExamSubmission) -> AnalysisOut:
    """The stored analysis, with a run nobody is finishing shown as failed."""
    analysis = AnalysisOut.model_validate_json(row.analysis)
    if (
        analysis.state == "grading" and row.id not in _running
        and (analysis.started_at is None or datetime.utcnow() - analysis.started_at > GRADING_STALE)
    ):
        analysis.state, analysis.reason = "failed", INTERRUPTED
    return analysis


def _load_job(session_factory, submission_id: UUID, revision: int):
    """The files of a run still wanted, else None."""
    with session_factory() as db:
        row = db.get(ExamSubmission, submission_id)
        if row is None or row.revision != revision:
            return None
        files = db.query(ExamFile).filter_by(submission_id=submission_id).order_by(ExamFile.position).all()
        db.expunge_all()
        return files


def _save_result(session_factory, submission_id: UUID, revision: int, analysis: str) -> bool:
    with session_factory() as db:
        effect = db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
            ).values(analysis=analysis)
        )
        db.commit()
        return effect.rowcount == 1


async def grade_job(
    session_factory, submission_id: UUID, revision: int,
    pages: list[ExamPage] | None = None, page_readings: list[PageReading] | None = None,
) -> None:
    """Read and grade one submission, then save the result if the submission is
    still at `revision` (a newer regrade wins). The result
    keeps the revision: starting a run is what changes it."""
    _running.add(submission_id)
    try:
        files = await run_in_threadpool(_load_job, session_factory, submission_id, revision)
        if files is None:
            return
        try:
            if pages is None and page_readings is None:
                uploads = [ExamUpload(f.role, f.name, f.media_type, await file_content(f)) for f in files]
                pages = await run_in_threadpool(render_uploads, uploads)
            analysis = await analyze_submission(pages or [], page_readings=page_readings)
        except HTTPException as exc:  # AI unavailable / out of quota, storage down
            analysis = AnalysisOut(state="failed", reason=str(exc.detail))
        except Exception:  # noqa: BLE001 - a result must always be written
            log.exception("Grading submission %s failed", submission_id)
            analysis = AnalysisOut(state="failed", reason=SERVER_ERROR)
        await run_in_threadpool(_save_result, session_factory, submission_id, revision, analysis.model_dump_json())
    finally:
        _running.discard(submission_id)


async def start_grading(session_factory, submission_id: UUID, revision: int, **inputs) -> None:
    if INLINE_GRADING:
        await grade_job(session_factory, submission_id, revision, **inputs)
    else:
        _running.add(submission_id)  # before the response says "grading"
        spawn(grade_job(session_factory, submission_id, revision, **inputs))


def _claim_resume(session_factory, submission_id: UUID, revision: int) -> int | None:
    """Mark an interrupted run as started again; the new revision, or None when
    it moved on meanwhile or ran out of starts (then it is marked failed)."""
    with session_factory() as db:
        row = db.get(ExamSubmission, submission_id)
        if row is None or row.revision != revision:
            return None
        analysis = AnalysisOut.model_validate_json(row.analysis)
        if analysis.state != "grading":
            return None
        if analysis.attempts >= MAX_STARTS:
            value = AnalysisOut(state="failed", reason=INTERRUPTED).model_dump_json()
        else:
            value = grading_analysis(analysis.attempts + 1)
        effect = db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
            ).values(revision=revision + 1, analysis=value)
        )
        db.commit()
        if effect.rowcount != 1 or analysis.attempts >= MAX_STARTS:
            return None
        return revision + 1


async def _resume_later(session_factory, submission_id: UUID, revision: int, wait: float) -> None:
    if wait > 0:
        await asyncio.sleep(wait)
    if submission_id in _running:
        return
    new_revision = await run_in_threadpool(_claim_resume, session_factory, submission_id, revision)
    if new_revision is not None:
        log.info("Grading submission %s again after an interruption", submission_id)
        await start_grading(session_factory, submission_id, new_revision)


def _grading_rows(session_factory) -> list[tuple[UUID, int, datetime | None]]:
    with session_factory() as db:
        rows = db.query(ExamSubmission.id, ExamSubmission.revision, ExamSubmission.analysis).filter(
            ExamSubmission.analysis.like('%"state":"grading"%'),
        ).all()
    out = []
    for submission_id, revision, raw in rows:
        analysis = AnalysisOut.model_validate_json(raw)
        if analysis.state == "grading":
            out.append((submission_id, revision, analysis.started_at))
    return out


async def recover_interrupted_grading(session_factory) -> int:
    """At boot: start again the runs a restart cut off (see RESUME_AFTER)."""
    rows = await run_in_threadpool(_grading_rows, session_factory)
    now = datetime.utcnow()
    for submission_id, revision, started_at in rows:
        wait = 0.0 if started_at is None else max(0.0, (started_at + RESUME_AFTER - now).total_seconds())
        spawn(_resume_later(session_factory, submission_id, revision, wait))
    return len(rows)


async def file_content(file: ExamFile) -> bytes:
    """A submission file's bytes: from storage, or from the row for files saved
    before files moved to storage."""
    if file.storage_key:
        try:
            return await storage.get(file.storage_key)
        except StorageError as exc:
            raise HTTPException(503, "Chưa tải được tệp bài nộp từ kho lưu trữ. Hãy thử lại sau.") from exc
    if file.content is None:
        raise HTTPException(404, "Không tìm thấy nội dung tệp của bài nộp.")
    return file.content


class ExamService:
    """A learner's own exam submissions: upload, background grading, regrading."""

    def __init__(self, db: Session):
        self.db = db
        # Background grading opens its own sessions on the same database.
        self.sessions = sessionmaker(autocommit=False, autoflush=False, bind=db.get_bind())

    async def submit(self, user: User, uploads: list[ExamUpload], pages: list[ExamPage]) -> SubmissionOut:
        """Save the files and a submission marked "grading", start grading it in
        the background and answer at once (the page asks again until done)."""
        if not settings.exam_handwriting_enabled and any(page.role == "answer" and not page.native_text for page in pages):
            raise HTTPException(422, HANDWRITING_DISABLED_MESSAGE)
        user_id = user.id
        submission_id = uuid4()
        files = [
            ExamFile(
                id=uuid4(), submission_id=submission_id, position=position, role=upload.role,
                name=upload.name, media_type=upload.media_type,
            )
            for position, upload in enumerate(uploads)
        ]
        # Files go to storage first: a submission row never points at a file
        # that is not there. If saving the row fails, the files are removed.
        try:
            for file, upload in zip(files, uploads):
                file.storage_key = exam_file_key(user_id, submission_id, file.id)
                await storage.put(file.storage_key, upload.content, upload.media_type)
        except StorageError as exc:
            await self._drop_files(user_id, submission_id)
            raise HTTPException(503, "Chưa lưu được tệp bài nộp. Hãy thử lại sau.") from exc
        row = ExamSubmission(
            id=submission_id, user_id=user_id, title="Bài thi cá nhân", analysis=grading_analysis(), revision=1,
        )
        try:
            await run_in_threadpool(self._insert, row, files)
        except Exception:
            await self._drop_files(user_id, submission_id)
            raise
        await start_grading(self.sessions, submission_id, 1, pages=pages)
        return await run_in_threadpool(self._fresh_detail, submission_id)

    def _insert(self, row: ExamSubmission, files: list[ExamFile]) -> None:
        self.db.add(row)
        try:
            self.db.flush()
            self.db.add_all(files)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def _fresh_detail(self, submission_id: UUID) -> SubmissionOut:
        self.db.expire_all()
        return self._detail(self.db.get(ExamSubmission, submission_id))

    @staticmethod
    async def _drop_files(user_id: UUID, submission_id: UUID) -> None:
        try:
            await storage.delete_prefix(exam_submission_prefix(user_id, submission_id))
        except StorageError:
            pass  # an orphan file costs a little storage, never a wrong result

    def personal_history(self, user: User) -> list[SubmissionSummary]:
        rows = self.db.query(ExamSubmission).filter_by(user_id=user.id)
        return [self._summary(row) for row in rows.order_by(ExamSubmission.created_at.desc(), ExamSubmission.id)]

    def _summary(self, row: ExamSubmission, analysis: AnalysisOut | None = None) -> SubmissionSummary:
        if analysis is None:
            analysis = shown_analysis(row)
        return SubmissionSummary(
            id=row.id, title=row.title, state=analysis.state, kind=analysis.kind,
            ai_total=analysis.total, max_total=analysis.max_total, created_at=row.created_at,
        )

    def _detail(self, row: ExamSubmission) -> SubmissionOut:
        analysis = shown_analysis(row)
        files = self.db.query(ExamFile.id, ExamFile.role, ExamFile.name, ExamFile.media_type).filter(
            ExamFile.submission_id == row.id,
        ).order_by(ExamFile.position)
        return SubmissionOut(
            **self._summary(row, analysis).model_dump(), revision=row.revision, analysis=analysis,
            files=[FileOut(id=file.id, role=file.role, name=file.name, media_type=file.media_type) for file in files],
        )

    def _own_submission(self, submission_id: UUID, user: User) -> ExamSubmission:
        row = self.db.get(ExamSubmission, submission_id)
        if row is None or row.user_id != user.id:
            raise HTTPException(404, "Không tìm thấy bài nộp.")
        return row

    def submission(self, submission_id: UUID, user: User) -> SubmissionOut:
        return self._detail(self._own_submission(submission_id, user))

    def file(self, submission_id: UUID, file_id: UUID, user: User) -> ExamFile:
        row = self._own_submission(submission_id, user)
        file = self.db.query(ExamFile).filter_by(id=file_id, submission_id=row.id).first()
        if file is None:
            raise HTTPException(404, "Không tìm thấy tệp của bài nộp.")
        return file

    async def regrade_personal(self, submission_id: UUID, user: User, revision: int) -> SubmissionOut:
        def begin() -> list[PageReading] | None:
            row = self._own_submission(submission_id, user)
            previous = shown_analysis(row)
            if previous.state == "grading":
                raise HTTPException(409, "Bài đang được AI chấm. Hãy đợi chấm xong.")
            if previous.state not in ("needs_review", "failed"):
                raise HTTPException(409, "Bài thi đã có điểm.")
            roles = {page.role for page in previous.pages if page.readable}
            can_reuse = {"exam", "answer"} <= roles and all(page.readable for page in previous.pages)
            if not can_reuse and not previous.review_items:
                can_reuse = bool(recoverable_choice_marks(previous.pages))
            can_reuse = can_reuse and all(page.ocr_version == EXAM_OCR_VERSION for page in previous.pages)
            if row.revision != revision:
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            effect = self.db.execute(
                update(ExamSubmission).where(
                    ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
                ).values(revision=revision + 1, analysis=grading_analysis())
            )
            if effect.rowcount != 1:
                self.db.rollback()
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            self.db.commit()
            return previous.pages if can_reuse else None

        readings = await run_in_threadpool(begin)
        await start_grading(self.sessions, submission_id, revision + 1, page_readings=readings)
        return await run_in_threadpool(self._fresh_detail, submission_id)
