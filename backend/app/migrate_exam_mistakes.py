"""Add `exam_mistakes.done` ("Câu cần làm lại", 16/12/2026), once, BEFORE the
code that reads it runs. Run by the operator on an explicitly chosen database,
like migrate_exam_files.py:

    EXAM_SCHEMA_DATABASE_URL=... python -m app.migrate_exam_mistakes          # look only
    EXAM_SCHEMA_DATABASE_URL=... python -m app.migrate_exam_mistakes --apply  # do it

Only adds an empty column: no row changes, and older code ignores it.
"""

import os
import sys

from sqlalchemy import create_engine, inspect, text


def add_done_column(connection, apply: bool) -> str:
    if "done" in {column["name"] for column in inspect(connection).get_columns("exam_mistakes")}:
        return "Đã có cột done, không cần làm gì."
    if not apply:
        return "Chưa có cột done."
    connection.execute(text("ALTER TABLE exam_mistakes ADD COLUMN done VARCHAR(12)"))
    return "Đã thêm cột done."


def main() -> None:
    url = os.environ.get("EXAM_SCHEMA_DATABASE_URL")
    if not url:
        raise SystemExit("Set EXAM_SCHEMA_DATABASE_URL to the approved target database.")
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            print(add_done_column(connection, "--apply" in sys.argv[1:]))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
