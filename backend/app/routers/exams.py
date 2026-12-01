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
from app.schemas.exam import SubmissionOut, SubmissionSummary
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


@router.post("/exams/submissions", response_model=SubmissionOut, status_code=201)
async def submit_personal(
    exam_files: list[UploadFile] = File(...),
    answer_files: list[UploadFile] = File(...),
    official_files: list[UploadFile] = File(default_factory=list),
    user: User = Depends(get_current_user),
    service: ExamService = Depends(get_exam_service),
):
    uploads, pages = await collect_uploads({
        "exam": exam_files, "answer": answer_files, "official": official_files,
    })
    return await service.submit(user, uploads, pages)


@router.get("/exams/submissions/{submission_id}", response_model=SubmissionOut)
def submission(
    submission_id: UUID, user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    return service.submission(submission_id, user)


@router.post("/exams/submissions/{submission_id}/regrade", response_model=SubmissionOut)
async def regrade_personal(
    submission_id: UUID, data: RegradeIn,
    user: User = Depends(get_current_user), service: ExamService = Depends(get_exam_service),
):
    return await service.regrade_personal(submission_id, user, data.revision)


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
