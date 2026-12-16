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
from app.schemas.exam import (
    AnalysisOut, ConfirmPagesIn, FileOut, FixReadingIn, FixReadingOut, ObservedChoice, PageReading, SubmissionOut,
    SubmissionSummary,
)
from app.models.exam_key_cache import ExamKeyCache
from app.models.exam_mistake import ExamMistake
from app.services.exam_mistakes import (
    graded_papers, known_topics, paper_mistakes, questions_to_redo, replaced_papers, save_mistakes, tag_mistakes,
)
from app.schemas.exam import GradingKey
from app.services.exam_grading import (
    KEY_CACHE, analyze_submission, fix_reading, ocr_version, read_submission, recoverable_choice_marks,
)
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
# P1: papers whose mistakes are being tagged (after the result is saved, G 7.1)
_tagging: set[UUID] = set()
# Tests grade inline (the request waits for the result) instead of spawning.
INLINE_GRADING = False


def grading_analysis(attempts: int = 1, pages: list[PageReading] | None = None) -> str:
    """A run starting. `pages`: the readings it grades from (confirmed by the
    learner, or reused) - kept so a run cut off by a restart grades from
    them again instead of reading the photos again."""
    return AnalysisOut(
        state="grading", reason=GRADING_NOTE, started_at=datetime.utcnow(), attempts=attempts, pages=pages or [],
    ).model_dump_json()


def checked_choices(read: list[ObservedChoice], checked: list[ObservedChoice]) -> list[ObservedChoice]:
    """The circled answers as the learner checked them. A row the learner did
    not change keeps what the AI read beside the mark. A row with no option is
    a blank answer: kept when the AI read that question on the page (one row
    per question, exam_sheet.py), else dropped."""
    before = {(item.label, tuple(sorted(item.selected_options))): item for item in read}
    by_number = {item.label for item in read if item.letter_only}
    kept = []
    for item in checked:
        if not item.selected_options and item.label not in by_number:
            continue
        same = before.get((item.label, tuple(sorted(item.selected_options))))
        kept.append(same.model_copy() if same else ObservedChoice(
            label=item.label, selected_options=item.selected_options, letter_only=item.label in by_number,
        ))
    return kept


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


def _known_topics(session_factory, submission_id: UUID) -> list[str]:
    try:
        with session_factory() as db:
            user_id = db.query(ExamSubmission.user_id).filter(ExamSubmission.id == submission_id).scalar()
            return known_topics(db, user_id) if user_id else []
    except Exception:  # noqa: BLE001 - only a naming hint
        return []


def _save_result(session_factory, submission_id: UUID, revision: int, analysis: str) -> bool:
    with session_factory() as db:
        effect = db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
            ).values(analysis=analysis)
        )
        db.commit()
        return effect.rowcount == 1


def _save_mistakes(session_factory, submission_id: UUID, revision: int, mistakes) -> None:
    """The paper's mistakes, only while the grading they come from is still
    the paper's latest (a regrade started meanwhile wins)."""
    try:
        with session_factory() as db:
            row = db.get(ExamSubmission, submission_id)
            if row is None or row.revision != revision:
                return
            save_mistakes(db, row.user_id, submission_id, mistakes)
            db.commit()
    except Exception:  # noqa: BLE001 - the result is saved; only the mistake list is not
        log.warning("Mistakes of submission %s not saved", submission_id, exc_info=True)


async def _tag_and_save(session_factory, submission_id: UUID, revision: int, analysis: AnalysisOut) -> None:
    """G5 / G 7.1: the topic and kind of each mistake, after the result is
    already shown. Never fails the grading."""
    try:
        topics = await run_in_threadpool(_known_topics, session_factory, submission_id) if analysis.grades else []
        mistakes = await tag_mistakes(analysis, topics)
        await run_in_threadpool(_save_mistakes, session_factory, submission_id, revision, mistakes)
    finally:
        _tagging.discard(submission_id)


class DbKeyCache:
    """The shared answer-key cache (cost step C3) in the database. A failure
    here never fails a grading: the question is simply solved again."""

    def __init__(self, session_factory):
        self.sessions = session_factory

    def _get(self, fingerprints: list[str]) -> dict[str, GradingKey]:
        with self.sessions() as db:
            rows = db.query(ExamKeyCache).filter(ExamKeyCache.fingerprint.in_(fingerprints)).all()
            found = {}
            for row in rows:
                try:
                    found[row.fingerprint] = GradingKey.model_validate_json(row.key)
                except ValueError:
                    continue
                row.used_count = (row.used_count or 0) + 1
                row.last_used_at = datetime.utcnow()
            db.commit()
            return found

    def _put(self, keys: dict[str, GradingKey]) -> None:
        with self.sessions() as db:
            known = {f for (f,) in db.query(ExamKeyCache.fingerprint).filter(ExamKeyCache.fingerprint.in_(list(keys)))}
            db.add_all(ExamKeyCache(fingerprint=f, key=key.model_dump_json()) for f, key in keys.items() if f not in known)
            db.commit()

    async def get(self, fingerprints: list[str]) -> dict[str, GradingKey]:
        try:
            return await run_in_threadpool(self._get, fingerprints)
        except Exception:  # noqa: BLE001 - grade without the cache
            log.warning("Exam key cache unavailable", exc_info=True)
            return {}

    async def put(self, keys: dict[str, GradingKey]) -> None:
        try:
            await run_in_threadpool(self._put, keys)
        except Exception:  # noqa: BLE001 - e.g. another run saved the same key first
            log.warning("Exam key cache not updated", exc_info=True)


async def grade_job(
    session_factory, submission_id: UUID, revision: int,
    pages: list[ExamPage] | None = None, page_readings: list[PageReading] | None = None,
) -> None:
    """Read and grade one submission, then save the result if the submission is
    still at `revision` (a newer regrade wins). The result
    keeps the revision: starting a run is what changes it."""
    _running.add(submission_id)
    KEY_CACHE.set(DbKeyCache(session_factory))
    graded = None  # set once graded: then this paper's mistakes are replaced
    try:
        files = await run_in_threadpool(_load_job, session_factory, submission_id, revision)
        if files is None:
            return
        try:
            if pages is None and page_readings is None:
                uploads = [ExamUpload(f.role, f.name, f.media_type, await file_content(f)) for f in files]
                pages = await run_in_threadpool(render_uploads, uploads)
            if page_readings is None and settings.exam_review_before_grading:
                # read only: the learner checks the readings, then confirm-pages grades
                analysis = await read_submission(pages or [])
            else:
                analysis = graded = await analyze_submission(pages or [], page_readings=page_readings)
        except HTTPException as exc:  # AI unavailable / out of quota, storage down
            analysis = AnalysisOut(state="failed", reason=str(exc.detail))
        except Exception:  # noqa: BLE001 - a result must always be written
            log.exception("Grading submission %s failed", submission_id)
            analysis = AnalysisOut(state="failed", reason=SERVER_ERROR)
        if graded is not None:
            _tagging.add(submission_id)  # before the result can be seen: its mistakes are still to come
        saved = await run_in_threadpool(_save_result, session_factory, submission_id, revision, analysis.model_dump_json())
    except BaseException:
        _tagging.discard(submission_id)
        raise
    finally:
        _running.discard(submission_id)
    # G 7.1: the learner sees the result first; mistakes are tagged after it
    if saved and graded is not None:
        await _tag_and_save(session_factory, submission_id, revision, graded)
    else:
        _tagging.discard(submission_id)


async def start_grading(session_factory, submission_id: UUID, revision: int, **inputs) -> None:
    if INLINE_GRADING:
        await grade_job(session_factory, submission_id, revision, **inputs)
    else:
        _running.add(submission_id)  # before the response says "grading"
        spawn(grade_job(session_factory, submission_id, revision, **inputs))


def _claim_resume(
    session_factory, submission_id: UUID, revision: int,
) -> tuple[int, list[PageReading]] | None:
    """Mark an interrupted run as started again: the new revision and the
    readings it was grading from (none: read the photos), or None when it
    moved on meanwhile or ran out of starts (then it is marked failed)."""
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
            value = grading_analysis(analysis.attempts + 1, analysis.pages)
        effect = db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
            ).values(revision=revision + 1, analysis=value)
        )
        db.commit()
        if effect.rowcount != 1 or analysis.attempts >= MAX_STARTS:
            return None
        return revision + 1, analysis.pages


async def _resume_later(session_factory, submission_id: UUID, revision: int, wait: float) -> None:
    if wait > 0:
        await asyncio.sleep(wait)
    if submission_id in _running:
        return
    claimed = await run_in_threadpool(_claim_resume, session_factory, submission_id, revision)
    if claimed is not None:
        new_revision, readings = claimed
        log.info("Grading submission %s again after an interruption", submission_id)
        await start_grading(session_factory, submission_id, new_revision, page_readings=readings or None)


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

    def mistakes(self, user: User) -> dict:
        """The missed questions to do again, by topic."""
        return questions_to_redo(self.db, user.id)

    def mark_mistake(self, mistake_id: UUID, user: User, done: str | None) -> None:
        row = self.db.get(ExamMistake, mistake_id)
        if row is None or row.user_id != user.id:
            raise HTTPException(404, "Câu này không còn trong danh sách (bài vừa được chấm lại hoặc đã xóa). Hãy tải lại trang.")
        row.done = done
        self.db.commit()

    def paper_mistakes(self, submission_id: UUID, user: User) -> dict:
        self._own_submission(submission_id, user)
        replaced = replaced_papers(graded_papers(self.db, user.id), keep=submission_id)
        return {"ready": submission_id not in _tagging, "items": paper_mistakes(self.db, user.id, submission_id, replaced)}

    async def delete(self, submission_id: UUID, user: User) -> None:
        """A paper with its files and mistakes. A grading still running finds
        no row to write to and stops there."""
        user_id = user.id
        await run_in_threadpool(self._delete_rows, submission_id, user)
        await self._drop_files(user_id, submission_id)

    def _delete_rows(self, submission_id: UUID, user: User) -> None:
        row = self._own_submission(submission_id, user)
        self.db.query(ExamMistake).filter(ExamMistake.submission_id == submission_id).delete()
        self.db.query(ExamFile).filter(ExamFile.submission_id == submission_id).delete()
        self.db.delete(row)
        self.db.commit()

    def personal_history(self, user: User) -> list[SubmissionSummary]:
        rows = self.db.query(ExamSubmission).filter_by(user_id=user.id)
        return [self._summary(row) for row in rows.order_by(ExamSubmission.created_at.desc(), ExamSubmission.id)]

    def _summary(self, row: ExamSubmission, analysis: AnalysisOut | None = None) -> SubmissionSummary:
        if analysis is None:
            analysis = shown_analysis(row)
        return SubmissionSummary(
            id=row.id, title=row.title, state=analysis.state, kind=analysis.kind,
            ai_total=analysis.total, max_total=analysis.max_total, created_at=row.created_at,
            # shown instead of a score: "x / y câu đúng"
            correct_count=sum(1 for grade in analysis.grades if grade.points >= grade.max_points) if analysis.grades else None,
            question_count=len(analysis.questions) if analysis.grades else None,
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

    async def confirm_pages(self, submission_id: UUID, user: User, data: ConfirmPagesIn) -> SubmissionOut:
        """The learner checked the readings of some pages (where the AI was
        unsure, or where they saw a misreading) and maybe corrected them:
        grade again FROM THOSE READINGS - the photos are not read again."""
        def begin() -> list[PageReading]:
            row = self._own_submission(submission_id, user)
            previous = shown_analysis(row)
            if previous.state == "grading":
                raise HTTPException(409, "Bài đang được AI chấm. Hãy đợi chấm xong.")
            if row.revision != data.revision:
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            if not previous.pages:
                raise HTTPException(409, "Bài này chưa có bản đọc để xác nhận. Hãy bấm Chấm lại.")
            readings = [page.model_copy(deep=True) for page in previous.pages]
            for change in data.pages:
                page = next((p for p in readings if (p.role, p.file, p.page) == (change.role, change.file, change.page)), None)
                if page is None:
                    raise HTTPException(422, f"Không có trang {change.page} của {change.file} trong bài này.")
                if change.choices is not None and page.role == "answer":
                    page.choices = checked_choices(page.choices, change.choices)
                if not change.text.strip() and not (page.role == "answer" and page.choices):
                    raise HTTPException(422, f"Trang {change.page} của {change.file} chưa có nội dung. Hãy chép lại trang này.")
                page.text, page.readable, page.confirmed = change.text.strip(), True, True
                page.disputes, page.reading_note = [], ""
                page.doubts = [item for item in page.doubts if item.label not in change.checked]
            effect = self.db.execute(
                update(ExamSubmission).where(
                    ExamSubmission.id == submission_id, ExamSubmission.revision == data.revision,
                ).values(revision=data.revision + 1, analysis=grading_analysis(pages=readings))
            )
            if effect.rowcount != 1:
                self.db.rollback()
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            self.db.commit()
            return readings

        readings = await run_in_threadpool(begin)
        await start_grading(self.sessions, submission_id, data.revision + 1, page_readings=readings)
        return await run_in_threadpool(self._fresh_detail, submission_id)

    async def fix_reading(self, submission_id: UUID, user: User, data: FixReadingIn) -> FixReadingOut:
        """The reading of a page corrected by the AI as the learner asks. Not
        saved: the learner sees it in the edit box, then confirms."""
        await run_in_threadpool(self._own_submission, submission_id, user)
        return FixReadingOut(text=await fix_reading(data.text, data.instruction))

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
            can_reuse = can_reuse and all(page.ocr_version == ocr_version() for page in previous.pages)
            if row.revision != revision:
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            effect = self.db.execute(
                update(ExamSubmission).where(
                    ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
                ).values(revision=revision + 1, analysis=grading_analysis(pages=previous.pages if can_reuse else None))
            )
            if effect.rowcount != 1:
                self.db.rollback()
                raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
            self.db.commit()
            return previous.pages if can_reuse else None

        readings = await run_in_threadpool(begin)
        await start_grading(self.sessions, submission_id, revision + 1, page_readings=readings)
        return await run_in_threadpool(self._fresh_detail, submission_id)
