"""Stuck documents: processing heartbeat, "Xử lý lại" and startup recovery."""
import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.database import Base, SessionLocal, engine
from app.models import Document, DocumentStatus
from app.services.document_service import DocumentService, recover_stuck_documents


@pytest.fixture(autouse=True)
def empty_documents():
    """The code under test opens its own sessions on app.database (the temporary
    SQLite set up in conftest): make sure its tables exist and hold no documents."""
    Base.metadata.create_all(
        bind=engine, tables=[t for t in Base.metadata.sorted_tables if not t.info.get("explicit_install")],
    )
    with SessionLocal() as db:
        db.query(Document).delete()
        db.commit()


def add_document(status, minutes_ago):
    """A document whose last heartbeat was `minutes_ago` minutes ago."""
    with SessionLocal() as db:
        doc = Document(
            id=uuid.uuid4(), user_id=uuid.uuid4(), filename="tai-lieu.pdf", file_path="documents/x.pdf",
            file_type="pdf", status=status,
        )
        db.add(doc)
        db.commit()
        when = datetime.utcnow() - timedelta(minutes=minutes_ago)
        db.query(Document).filter(Document.id == doc.id).update({Document.updated_at: when}, synchronize_session=False)
        db.commit()
        return doc.id, doc.user_id


def load(document_id):
    with SessionLocal() as db:
        return db.query(Document).filter(Document.id == document_id).one()


# ---------------------------------------------------------------- heartbeat

def test_heartbeat_moves_updated_at_forward():
    document_id, _ = add_document(DocumentStatus.OCR_PROCESSING, minutes_ago=30)

    DocumentService._heartbeat(document_id)

    assert datetime.utcnow() - load(document_id).updated_at < timedelta(seconds=30)


# Per page / per figure heartbeats: tests/test_pdf_pipeline.py


# ---------------------------------------------------------------- "Xử lý lại"

def reprocess(document_id, user_id):
    with SessionLocal() as db:
        return DocumentService(db).reprocess_document(document_id, user_id).status


def test_reprocess_is_refused_while_the_heartbeat_is_recent():
    document_id, user_id = add_document(DocumentStatus.OCR_PROCESSING, minutes_ago=2)

    with pytest.raises(HTTPException) as refused:
        reprocess(document_id, user_id)

    assert refused.value.status_code == 409
    assert load(document_id).status == DocumentStatus.OCR_PROCESSING


def test_reprocess_is_allowed_once_the_document_has_been_silent_5_minutes():
    document_id, user_id = add_document(DocumentStatus.OCR_PROCESSING, minutes_ago=6)

    assert reprocess(document_id, user_id) == DocumentStatus.UPLOADED


def test_a_failed_document_can_be_reprocessed_at_once():
    document_id, user_id = add_document(DocumentStatus.FAILED, minutes_ago=0)

    assert reprocess(document_id, user_id) == DocumentStatus.UPLOADED


# ---------------------------------------------------------------- startup recovery

def test_startup_recovers_only_documents_silent_for_5_minutes(monkeypatch):
    started = []

    def fake_process(self, document_id, user_id):
        started.append(document_id)
        return asyncio.sleep(0)

    monkeypatch.setattr(DocumentService, "process_document", fake_process)
    running_elsewhere, _ = add_document(DocumentStatus.EMBEDDING, minutes_ago=1)
    cut_off_long_ago, _ = add_document(DocumentStatus.OCR_PROCESSING, minutes_ago=20)
    ready, _ = add_document(DocumentStatus.READY, minutes_ago=60)
    failed, _ = add_document(DocumentStatus.FAILED, minutes_ago=60)

    count = asyncio.run(recover_stuck_documents())

    assert count == 1 and started == [cut_off_long_ago]
    assert load(cut_off_long_ago).status == DocumentStatus.UPLOADED
    assert load(running_elsewhere).status == DocumentStatus.EMBEDDING
    assert load(ready).status == DocumentStatus.READY and load(failed).status == DocumentStatus.FAILED
