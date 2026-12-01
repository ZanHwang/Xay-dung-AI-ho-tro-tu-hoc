"""Move exam submission files out of Postgres into storage (R2), once.

Files used to be saved in `exam_files.content`; they now live in storage under
`exam_files.storage_key` (Neon's free plan has 0.5 GB for everything). Run by
the operator on an explicitly chosen database, like install_exam_schema.py:

    EXAM_SCHEMA_DATABASE_URL=... python -m app.migrate_exam_files          # look only
    EXAM_SCHEMA_DATABASE_URL=... python -m app.migrate_exam_files --apply  # do it

Safe to run again: a file already moved is skipped, and each file is stored
before its row stops holding the bytes, so an interrupted run loses nothing.
"""

import asyncio
import os
import sys

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.models.exam import ExamFile, ExamSubmission
from app.services.storage import exam_file_key, storage


def add_storage_column(connection) -> list[str]:
    """Postgres DDL for the new column; returns what it changed."""
    changed = []
    columns = {column["name"]: column for column in inspect(connection).get_columns(ExamFile.__tablename__)}
    if "storage_key" not in columns:
        connection.execute(text("ALTER TABLE exam_files ADD COLUMN storage_key VARCHAR(255)"))
        changed.append("thêm cột storage_key")
    if not columns["content"]["nullable"]:
        connection.execute(text("ALTER TABLE exam_files ALTER COLUMN content DROP NOT NULL"))
        changed.append("cho phép content rỗng")
    return changed


async def move_files(db: Session, apply: bool) -> tuple[int, int]:
    """(files still in the database, bytes they hold); with apply, moves them."""
    pending = (
        db.query(ExamFile.id, ExamSubmission.user_id, ExamFile.submission_id)
        .join(ExamSubmission, ExamSubmission.id == ExamFile.submission_id)
        .filter(ExamFile.storage_key.is_(None), ExamFile.content.isnot(None))
        .all()
    )
    total = 0
    for file_id, user_id, submission_id in pending:
        row = db.get(ExamFile, file_id)
        total += len(row.content)
        if not apply:
            continue
        key = exam_file_key(user_id, submission_id, file_id)
        await storage.put(key, row.content, row.media_type)
        if await storage.get(key) != row.content:
            raise RuntimeError(f"Tệp {file_id} đọc lại từ kho không khớp; dừng, chưa xóa gì.")
        row.storage_key, row.content = key, None
        db.commit()
    return len(pending), total


def main() -> None:
    url = os.environ.get("EXAM_SCHEMA_DATABASE_URL")
    if not url:
        raise SystemExit("Set EXAM_SCHEMA_DATABASE_URL to the approved target database.")
    apply = "--apply" in sys.argv[1:]
    engine = create_engine(url)
    try:
        if apply:
            with engine.begin() as connection:
                print("Schema:", ", ".join(add_storage_column(connection)) or "đã đủ")
        else:
            with engine.connect() as connection:
                names = {column["name"] for column in inspect(connection).get_columns(ExamFile.__tablename__)}
                if "storage_key" not in names:  # nothing changed yet: every stored file is to move
                    count, size = connection.execute(text(
                        "SELECT count(*), coalesce(sum(length(content)), 0) FROM exam_files WHERE content IS NOT NULL"
                    )).one()
                    print(f"Chưa có cột storage_key. Cần chuyển {count} tệp ({size / 1024:.0f} KB).")
                    return
        with Session(engine) as db:
            count, size = asyncio.run(move_files(db, apply))
        print(f"{'Đã chuyển' if apply else 'Cần chuyển'} {count} tệp ({size / 1024:.0f} KB).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
