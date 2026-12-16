from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import inspect
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database import get_db
from app.models import User
from app.models.exam import ExamSubmission
from app.schemas.exam import ConfirmPagesIn, FixReadingIn, FixReadingOut, MistakeDoneIn, SubmissionOut, SubmissionSummary
from app.services.exam_service import ExamService, file_content
from app.services.exam_uploads import collect_uploads
from app.utils.security import get_current_user

router = APIRouter()


class RegradeIn(BaseModel):
    revision: int = Field(ge=1)


# The exam tables are installed once per database (install_exam_schema.py).
# Checked until they are found, then remembered: no extra query per request.
_tables_found = False


def get_exam_service(
    db: Session = Depends(get_db), _user: User = Depends(get_current_user),
) -> ExamService:
    global _tables_found
    if not _tables_found:
        if not inspect(db.connection()).has_table(ExamSubmission.__tablename__):
            raise HTTPException(503, "Chưa cài đặt schema chấm bài thi trên cơ sở dữ liệu này.")
        _tables_found = True
    return ExamService(db)


@router.get("/exams/history", response_model=list[SubmissionSummary])
def history(user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service)):
    return service.personal_history(user)


@router.get("/exams/mistakes")
def mistakes(user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service)):
    """"Câu cần làm lại": the questions missed in this learner's graded papers, by topic."""
    return service.mistakes(user)


@router.put("/exams/mistakes/{mistake_id}", status_code=204)
def mark_mistake(
    mistake_id: UUID, data: MistakeDoneIn,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    """Done with this question (or, with null, back on the list)."""
    service.mark_mistake(mistake_id, user, data.done)


@router.post("/exams/submissions", response_model=SubmissionOut, status_code=201)
async def submit_personal(
    exam_files: list[UploadFile] = File(default_factory=list),
    answer_files: list[UploadFile] = File(default_factory=list),
    official_files: list[UploadFile] = File(default_factory=list),
    combined_files: list[UploadFile] = File(default_factory=list),
    user: User = Depends(get_current_user),
    service: ExamService = Depends(get_exam_service),
):
    uploads, pages = await collect_uploads({
        "exam": exam_files, "answer": answer_files, "official": official_files, "combined": combined_files,
    })
    return await service.submit(user, uploads, pages)


@router.get("/exams/submissions/{submission_id}", response_model=SubmissionOut)
def submission(
    submission_id: UUID, user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    return service.submission(submission_id, user)


@router.delete("/exams/submissions/{submission_id}", status_code=204)
async def delete_submission(
    submission_id: UUID, user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    await service.delete(submission_id, user)


@router.get("/exams/submissions/{submission_id}/mistakes")
def submission_mistakes(
    submission_id: UUID, user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    """P1: this paper's mistakes, each with how often its topic went wrong;
    ready=false while they are still being tagged after the grading."""
    return service.paper_mistakes(submission_id, user)


@router.post("/exams/submissions/{submission_id}/regrade", response_model=SubmissionOut)
async def regrade_personal(
    submission_id: UUID, data: RegradeIn,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    return await service.regrade_personal(submission_id, user, data.revision)


@router.post("/exams/submissions/{submission_id}/confirm-pages", response_model=SubmissionOut)
async def confirm_pages(
    submission_id: UUID, data: ConfirmPagesIn,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    """The learner's checked / corrected readings: grade again from them."""
    return await service.confirm_pages(submission_id, user, data)


@router.post("/exams/submissions/{submission_id}/fix-reading", response_model=FixReadingOut)
async def fix_reading(
    submission_id: UUID, data: FixReadingIn,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    """'Nhờ AI sửa': the page reading corrected as the learner asks (not saved)."""
    return await service.fix_reading(submission_id, user, data)


@router.get("/exams/submissions/{submission_id}/files/{file_id}")
async def submission_file(
    submission_id: UUID, file_id: UUID,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    file = await run_in_threadpool(service.file, submission_id, file_id, user)
    content = await file_content(file)
    return Response(content, media_type=file.media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.name, safe='')}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
