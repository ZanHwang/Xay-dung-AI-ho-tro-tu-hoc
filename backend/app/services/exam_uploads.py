from dataclasses import dataclass
from pathlib import PurePosixPath

import fitz
from fastapi import HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.schemas.exam import FileRole, UploadRole

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_UPLOAD_BYTES = 24 * 1024 * 1024
MAX_PAGES = 12
MAX_FILES_PER_ROLE = 6
# Work done on the question paper itself: one photo per sheet, so up to a
# whole submission's pages (each photo counts once, not as question + answer).
MAX_COMBINED_FILES = MAX_PAGES
HANDWRITING_DISABLED_MESSAGE = (
    "Nhận diện bài làm viết tay hoặc bằng ảnh đang tạm tắt. "
    "Hãy dùng PDF tự luận có chữ có thể chọn và sao chép."
)


@dataclass(frozen=True)
class ExamUpload:
    # "combined": a page holding the printed questions and the learner's work.
    role: UploadRole
    name: str
    media_type: str
    content: bytes


@dataclass(frozen=True)
class ExamPage:
    role: FileRole
    name: str
    number: int
    image: bytes
    native_text: str = ""
    # Read from a "combined" photo: the printed questions and the learner's
    # work share the page, each reading keeps only its own part.
    on_paper: bool = False


# G 6.3: the vision API shrinks a page to about 768 px on its short side, so
# the small handwriting of a sharp, tall page loses detail. Such a page can be
# read as a top and a bottom half (each kept at ~768 px on its short side,
# about 1.4-1.5x the detail). Only pages sharper than the API keeps qualify.
SPLIT_MIN_WIDTH, SPLIT_MIN_HEIGHT = 1000, 1400
SPLIT_TOP_END, SPLIT_BOTTOM_START = 0.55, 0.45  # 10% overlap: no line lost at the cut


def page_halves(image: bytes) -> tuple[bytes, bytes] | None:
    """The top and bottom halves (JPEG) of a tall, sharp page image; None for
    any other image (small, landscape, unreadable)."""
    try:
        with fitz.open(stream=image, filetype=file_format(image)[0]) as document:
            page = document[0]
            size = fitz.Pixmap(image)
            width, height = size.width, size.height
            if width < SPLIT_MIN_WIDTH or height < SPLIT_MIN_HEIGHT or height <= width:
                return None
            scale = width / page.rect.width
            rect = page.rect

            def part(top: float, bottom: float) -> bytes:
                clip = fitz.Rect(rect.x0, rect.y0 + rect.height * top, rect.x1, rect.y0 + rect.height * bottom)
                pixels = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csRGB)
                return pixels.tobytes("jpeg", jpg_quality=92)

            return part(0, SPLIT_TOP_END), part(SPLIT_BOTTOM_START, 1)
    except (RuntimeError, ValueError, IndexError, HTTPException):
        return None


def file_format(content: bytes) -> tuple[str, str]:
    if content.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpeg", "image/jpeg"
    raise HTTPException(422, "Chỉ hỗ trợ tệp PDF, PNG hoặc JPEG hợp lệ.")


async def collect_uploads(groups: dict[UploadRole, list[UploadFile]]) -> tuple[list[ExamUpload], list[ExamPage]]:
    uploads = []
    size = 0
    if groups.get("combined") and (groups.get("exam") or groups.get("answer")):
        raise HTTPException(422, "Chọn một kiểu nộp: đề và bài làm riêng, hoặc làm ngay trên đề.")
    if not groups.get("combined") and not (groups.get("exam") and groups.get("answer")):
        raise HTTPException(422, "Cần tải đề và bài làm, hoặc ảnh làm ngay trên đề.")
    if len(groups.get("combined", [])) > MAX_COMBINED_FILES:
        raise HTTPException(422, f"Làm ngay trên đề nhận tối đa {MAX_COMBINED_FILES} ảnh hoặc tệp.")
    if any(len(files) > MAX_FILES_PER_ROLE for role, files in groups.items() if role != "combined"):
        raise HTTPException(422, f"Mỗi mục nhận tối đa {MAX_FILES_PER_ROLE} tệp.")
    for role, files in groups.items():
        for file in files:
            data = await file.read(MAX_FILE_BYTES + 1)
            size += len(data)
            if len(data) > MAX_FILE_BYTES or size > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "Tối đa 8 MB mỗi tệp và 24 MB cho một bài nộp.")
            name = PurePosixPath((file.filename or "tai-lieu").replace("\\", "/")).name
            name = "".join(char for char in name if char.isprintable())[:255] or "tai-lieu"
            uploads.append(ExamUpload(role, name, file_format(data)[1], data))
    pages = await run_in_threadpool(render_uploads, uploads)
    return uploads, pages


def render_uploads(uploads: list[ExamUpload]) -> list[ExamPage]:
    """Each page of each file, as an image. A "combined" page is read twice
    (its questions, then the learner's work) but counts once in the limit."""
    pages = []
    counted = 0
    for upload in uploads:
        try:
            kind, _ = file_format(upload.content)
            with fitz.open(stream=upload.content, filetype=kind) as document:
                if document.needs_pass or not document.page_count:
                    raise ValueError("No readable pages")
                counted += document.page_count
                if counted > MAX_PAGES:
                    raise HTTPException(422, f"Tổng số trang và ảnh tối đa là {MAX_PAGES}.")
                for page in document:
                    native_text = ""
                    if kind == "pdf":
                        text = page.get_text("text", sort=True).strip()
                        if (
                            1 <= len(text) <= 18000 and "\ufffd" not in text
                            and not page.get_image_info() and not page.get_drawings()
                            and page.first_annot is None and page.first_widget is None
                        ):
                            native_text = text
                    side = max(page.rect.width, page.rect.height)
                    if side <= 0 or side > 12000:
                        raise ValueError("Unsupported page size")
                    scale = min(2.8, 2000 / side)
                    pixels = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
                    if min(pixels.width, pixels.height) < 16:
                        raise ValueError("Invalid page dimensions")
                    image = pixels.tobytes("jpeg", jpg_quality=92)
                    if upload.role == "combined":
                        # Embedded PDF text mixes questions and answers: read the image.
                        pages.extend(ExamPage(role, upload.name, page.number + 1, image, on_paper=True)
                                     for role in ("exam", "answer"))
                    else:
                        pages.append(ExamPage(upload.role, upload.name, page.number + 1, image, native_text))
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(422, f"Không đọc được tệp {upload.name}. Hãy thử tệp khác.") from exc
    return pages
