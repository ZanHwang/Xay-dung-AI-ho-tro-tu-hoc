import asyncio
import logging
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.utils.background import spawn

from app.models import User
from app.models.exam import ExamAssignment, ExamFile, ExamSubmission
from app.schemas.exam import (
    AnalysisOut, AssignmentIn, AssignmentOut, AssignmentSummary, FileOut, FinalizeIn,
    OfficialOut, PageReading, Question, SubmissionOut, SubmissionSummary, TeacherQuestion,
)
from app.services.classes_service import ClassService
from app.services.exam_grading import EXAM_OCR_VERSION, analyze_submission, recoverable_choice_marks
from app.config import settings
from app.services.exam_uploads import HANDWRITING_DISABLED_MESSAGE, ExamPage, ExamUpload, render_uploads
from app.services.storage import StorageError, exam_file_key, exam_submission_prefix, storage

assignment_questions = TypeAdapter(list[TeacherQuestion])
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
    """(questions, files) of a run still wanted, else None."""
    with session_factory() as db:
        row = db.get(ExamSubmission, submission_id)
        if row is None or row.revision != revision or row.official:
            return None
        questions = None
        if row.assignment_id is not None:
            questions = assignment_questions.validate_json(db.get(ExamAssignment, row.assignment_id).questions)
        files = db.query(ExamFile).filter_by(submission_id=submission_id).order_by(ExamFile.position).all()
        db.expunge_all()
        return questions, files


def _save_result(session_factory, submission_id: UUID, revision: int, analysis: str) -> bool:
    with session_factory() as db:
        effect = db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
                ExamSubmission.official.is_(None),
            ).values(analysis=analysis)
        )
        db.commit()
        return effect.rowcount == 1


async def grade_job(
    session_factory, submission_id: UUID, revision: int,
    pages: list[ExamPage] | None = None, page_readings: list[PageReading] | None = None,
) -> None:
    """Read and grade one submission, then save the result if the submission is
    still at `revision` (a newer regrade or a finalized score wins). The result
    keeps the revision: starting a run is what changes it."""
    _running.add(submission_id)
    try:
        job = await run_in_threadpool(_load_job, session_factory, submission_id, revision)
        if job is None:
            return
        questions, files = job
        try:
            if pages is None and page_readings is None:
                uploads = [ExamUpload(f.role, f.name, f.media_type, await file_content(f)) for f in files]
                pages = await run_in_threadpool(render_uploads, uploads)
            analysis = await analyze_submission(pages or [], questions, page_readings=page_readings)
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
        if row is None or row.revision != revision or row.official:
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
            ExamSubmission.official.is_(None),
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
    def __init__(self, db: Session):
        self.db = db
        self.classes = ClassService(db)
        # Background grading opens its own sessions on the same database.
        self.sessions = sessionmaker(autocommit=False, autoflush=False, bind=db.get_bind())

    def _assignment(self, class_id: UUID, assignment_id: UUID) -> ExamAssignment:
        assignment = self.db.get(ExamAssignment, assignment_id)
        if assignment is None or assignment.class_id != class_id:
            raise HTTPException(404, "Không tìm thấy đề thi trong lớp.")
        return assignment

    def _assignment_summary(self, row: ExamAssignment, **extra) -> AssignmentSummary:
        questions = assignment_questions.validate_json(row.questions)
        return AssignmentSummary(
            id=row.id, title=row.title, created_at=row.created_at, question_count=len(questions),
            max_total=sum(q.max_points for q in questions), **extra,
        )

    def list_assignments(self, class_id: UUID, user: User) -> list[AssignmentSummary]:
        room = self.classes.require_member(class_id, user)
        assignments = self.db.query(ExamAssignment).filter_by(class_id=class_id)
        ids = assignments.with_entities(ExamAssignment.id)
        submissions = self.db.query(ExamSubmission).filter(ExamSubmission.assignment_id.in_(ids.statement))
        if user.role == "teacher" and room.teacher_id == user.id:
            counts = dict(submissions.with_entities(
                ExamSubmission.assignment_id, func.count(ExamSubmission.id),
            ).group_by(ExamSubmission.assignment_id).all())
            extra = {assignment_id: {"submission_count": count} for assignment_id, count in counts.items()}
            default = {"submission_count": 0}
        else:
            own = submissions.filter_by(user_id=user.id).with_entities(ExamSubmission.assignment_id, ExamSubmission.id)
            extra = {assignment_id: {"submission_id": submission_id} for assignment_id, submission_id in own}
            default = {}
        return [
            self._assignment_summary(row, **extra.get(row.id, default))
            for row in assignments.order_by(ExamAssignment.created_at.desc(), ExamAssignment.id)
        ]

    def create_assignment(self, class_id: UUID, user: User, data: AssignmentIn) -> AssignmentOut:
        self.classes.require_owner(class_id, user)
        row = ExamAssignment(
            class_id=class_id, title=data.title,
            questions=assignment_questions.dump_json(data.questions).decode(),
        )
        self.db.add(row)
        self.db.commit()
        return AssignmentOut(**self._assignment_summary(row, submission_count=0).model_dump(), questions=data.questions)

    def assignment(self, class_id: UUID, assignment_id: UUID, user: User) -> AssignmentOut:
        room = self.classes.require_member(class_id, user)
        row = self._assignment(class_id, assignment_id)
        questions = assignment_questions.validate_json(row.questions)
        if user.role != "teacher" or room.teacher_id != user.id:
            questions = [Question.model_validate(q.model_dump()) for q in questions]
        return AssignmentOut(**self._assignment_summary(row).model_dump(), questions=questions)

    def assignment_for_submission(self, class_id: UUID, assignment_id: UUID, user: User) -> ExamAssignment:
        if user.role != "student":
            raise HTTPException(403, "Chỉ học sinh trong lớp mới có thể nộp bài.")
        self.classes.require_member(class_id, user)
        row = self._assignment(class_id, assignment_id)
        if self.db.query(ExamSubmission.id).filter_by(assignment_id=row.id, user_id=user.id).first():
            raise HTTPException(409, "Bạn đã nộp bài cho đề này.")
        return row

    async def submit(
        self, user: User, uploads: list[ExamUpload], pages: list[ExamPage],
        assignment: ExamAssignment | None = None,
    ) -> SubmissionOut:
        """Save the files and a submission marked "grading", start grading it in
        the background and answer at once (the page asks again until done)."""
        if not settings.exam_handwriting_enabled and any(page.role == "answer" and not page.native_text for page in pages):
            raise HTTPException(422, HANDWRITING_DISABLED_MESSAGE)
        user_id = user.id
        assignment_id = assignment.id if assignment is not None else None
        title = assignment.title if assignment is not None else "Bài thi cá nhân"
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
            id=submission_id, user_id=user_id, assignment_id=assignment_id, title=title,
            analysis=grading_analysis(), revision=1,
        )
        try:
            await run_in_threadpool(self._insert, row, files)
        except Exception:
            await self._drop_files(user_id, submission_id)
            raise
        await start_grading(self.sessions, submission_id, 1, pages=pages)
        return await run_in_threadpool(self._fresh_detail, submission_id, assignment_id is None)

    def _insert(self, row: ExamSubmission, files: list[ExamFile]) -> None:
        self.db.add(row)
        try:
            self.db.flush()
            self.db.add_all(files)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            if row.assignment_id and self.db.query(ExamSubmission.id).filter_by(
                assignment_id=row.assignment_id, user_id=row.user_id,
            ).first():
                raise HTTPException(409, "Bạn đã nộp bài cho đề này.") from None
            raise
        except Exception:
            self.db.rollback()
            raise

    def _fresh_detail(self, submission_id: UUID, show_grading: bool) -> SubmissionOut:
        self.db.expire_all()
        return self._detail(self.db.get(ExamSubmission, submission_id), show_grading=show_grading)

    @staticmethod
    async def _drop_files(user_id: UUID, submission_id: UUID) -> None:
        try:
            await storage.delete_prefix(exam_submission_prefix(user_id, submission_id))
        except StorageError:
            pass  # an orphan file costs a little storage, never a wrong result

    def personal_history(self, user: User) -> list[SubmissionSummary]:
        rows = self.db.query(ExamSubmission).filter_by(user_id=user.id, assignment_id=None)
        return [self._summary(row) for row in rows.order_by(ExamSubmission.created_at.desc(), ExamSubmission.id)]

    def classroom_submissions(self, class_id: UUID, assignment_id: UUID, user: User) -> list[SubmissionSummary]:
        self.classes.require_owner(class_id, user)
        self._assignment(class_id, assignment_id)
        rows = (
            self.db.query(ExamSubmission, User.full_name)
            .join(User, User.id == ExamSubmission.user_id)
            .filter(ExamSubmission.assignment_id == assignment_id)
            .order_by(ExamSubmission.created_at.desc(), ExamSubmission.id)
        )
        return [self._summary(row, student_name=name) for row, name in rows]

    def _summary(self, row: ExamSubmission, analysis=None, official=None, student_name=None) -> SubmissionSummary:
        if analysis is None:
            analysis = shown_analysis(row)
        if official is None and row.official:
            official = OfficialOut.model_validate_json(row.official)
        return SubmissionSummary(
            id=row.id, title=row.title, state="finalized" if official else analysis.state,
            kind=analysis.kind, ai_total=analysis.total, max_total=analysis.max_total,
            official_total=official.total if official else None, created_at=row.created_at, student_name=student_name,
        )

    def _detail(self, row: ExamSubmission, *, show_grading: bool) -> SubmissionOut:
        analysis = shown_analysis(row)
        official = OfficialOut.model_validate_json(row.official) if row.official else None
        files = self.db.query(ExamFile.id, ExamFile.role, ExamFile.name, ExamFile.media_type).filter(
            ExamFile.submission_id == row.id,
        ).order_by(ExamFile.position)
        if not show_grading:
            analysis.grades = []
            analysis.pages = []
        return SubmissionOut(
            **self._summary(row, analysis, official).model_dump(),
            revision=row.revision, analysis=analysis, official=official,
            files=[FileOut(id=file.id, role=file.role, name=file.name, media_type=file.media_type) for file in files],
        )

    def _get_submission(self, submission_id: UUID, user: User) -> tuple[ExamSubmission, bool]:
        row = self.db.get(ExamSubmission, submission_id)
        if row is None:
            raise HTTPException(404, "Không tìm thấy bài nộp.")
        if row.assignment_id is None:
            if row.user_id != user.id:
                raise HTTPException(404, "Không tìm thấy bài nộp.")
            return row, True
        assignment = self.db.get(ExamAssignment, row.assignment_id)
        if row.user_id == user.id:
            self.classes.require_member(assignment.class_id, user)
            return row, False
        self.classes.require_owner(assignment.class_id, user)
        return row, True

    def submission(self, submission_id: UUID, user: User) -> SubmissionOut:
        row, show_grading = self._get_submission(submission_id, user)
        return self._detail(row, show_grading=show_grading)

    def file(self, submission_id: UUID, file_id: UUID, user: User) -> ExamFile:
        row, _ = self._get_submission(submission_id, user)
        file = self.db.query(ExamFile).filter_by(id=file_id, submission_id=row.id).first()
        if file is None:
            raise HTTPException(404, "Không tìm thấy tệp của bài nộp.")
        return file

    def _assigned_submission(
        self, class_id: UUID, assignment_id: UUID, submission_id: UUID, user: User,
    ) -> tuple[ExamSubmission, ExamAssignment]:
        self.classes.require_owner(class_id, user)
        assignment = self._assignment(class_id, assignment_id)
        row = self.db.query(ExamSubmission).filter_by(id=submission_id, assignment_id=assignment.id).first()
        if row is None:
            raise HTTPException(404, "Không tìm thấy bài nộp của đề này.")
        if row.official:
            raise HTTPException(409, "Điểm chính thức đã được chốt.")
        if shown_analysis(row).state == "grading":
            raise HTTPException(409, "Bài đang được AI chấm. Hãy đợi chấm xong.")
        return row, assignment

    def _update_result(self, submission_id: UUID, revision: int, **changes) -> SubmissionOut:
        effect = self.db.execute(
            update(ExamSubmission).where(
                ExamSubmission.id == submission_id, ExamSubmission.revision == revision,
                ExamSubmission.official.is_(None),
            ).values(revision=revision + 1, **changes)
        )
        if effect.rowcount != 1:
            self.db.rollback()
            raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
        self.db.commit()
        return self._detail(self.db.get(ExamSubmission, submission_id), show_grading=True)

    async def regrade(
        self, class_id: UUID, assignment_id: UUID, submission_id: UUID, user: User, revision: int,
    ) -> SubmissionOut:
        def begin() -> SubmissionOut:
            row, _ = self._assigned_submission(class_id, assignment_id, submission_id, user)
            return self._begin_regrade(row, revision)

        await run_in_threadpool(begin)
        await start_grading(self.sessions, submission_id, revision + 1)
        return await run_in_threadpool(self._fresh_detail, submission_id, True)

    async def regrade_personal(self, submission_id: UUID, user: User, revision: int) -> SubmissionOut:
        def begin() -> list[PageReading] | None:
            row = self.db.query(ExamSubmission).filter_by(id=submission_id, user_id=user.id, assignment_id=None).first()
            if row is None:
                raise HTTPException(404, "Không tìm thấy bài thi cá nhân.")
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
            self._begin_regrade(row, revision)
            return previous.pages if can_reuse else None

        readings = await run_in_threadpool(begin)
        await start_grading(self.sessions, submission_id, revision + 1, page_readings=readings)
        return await run_in_threadpool(self._fresh_detail, submission_id, True)

    def _begin_regrade(self, row: ExamSubmission, revision: int) -> SubmissionOut:
        if row.revision != revision:
            raise HTTPException(409, "Bài nộp đã thay đổi. Hãy mở lại trước khi tiếp tục.")
        return self._update_result(row.id, revision, analysis=grading_analysis())

    def finalize(
        self, class_id: UUID, assignment_id: UUID, submission_id: UUID, user: User, data: FinalizeIn,
    ) -> SubmissionOut:
        _, assignment = self._assigned_submission(class_id, assignment_id, submission_id, user)
        questions = assignment_questions.validate_json(assignment.questions)
        scores = {item.id: item for item in data.scores}
        if scores.keys() != {q.id for q in questions} or len(scores) != len(data.scores):
            raise HTTPException(422, "Cần nhập đúng một điểm cho mỗi câu của đề thi.")
        if any(scores[q.id].points > q.max_points for q in questions):
            raise HTTPException(422, "Điểm một câu không được vượt điểm tối đa trong đề.")
        official = OfficialOut(
            total=sum(item.points for item in data.scores), scores=[scores[q.id] for q in questions],
            comment=data.comment.strip(), finalized_at=datetime.utcnow(),
        )
        return self._update_result(submission_id, data.revision, official=official.model_dump_json())
