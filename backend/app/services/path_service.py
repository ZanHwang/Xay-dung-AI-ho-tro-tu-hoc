"""Learning path (lộ trình) service.

Lộ trình is grouped PER DOCUMENT: each READY document of the subject that has
topics of its own (Document.topics_json, AI-detected + AI-ordered just for
that document - see QuizService.ensure_document_topics) gets its own
independent ordered topic list and its own independent done/current/locked
gating. Documents never block each other - finishing every topic in document
A is not required to start document B's topics. A topic is "done" once the
user has scored >= COMPLETION_THRESHOLD on a quiz scoped to that exact
(document, topic) pair (Quiz.document_id + Quiz.topic). Topic order is
load-bearing within each document's own group: topics after the first
not-yet-done one in that SAME group are REALLY locked (no Học/Luyện tập entry
point at all - see start_practice and the frontend's path-tab.tsx).

This supersedes the previous subject-wide merged list that used to live on
Subject (suggested_topics_json/topics_order_ready - removed, owner-confirmed
cleanup).
"""
import json
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, OperationalError
from fastapi import HTTPException

from app.models import Subject, Quiz, QuizQuestion, QuizResult, Document, DocumentStatus, DocumentStudy, TopicLesson, Conversation, Message
from app.ai.llm import llm_manager
from app.ai.rag import RAGPipeline
from app.services.quiz_service import QuizService, start_topic_backfill
from app.config import settings

# A topic is "done" once the best score on a quiz scoped to it reaches this.
COMPLETION_THRESHOLD = 0.70
# Lộ trình practice size: (at most this many relevant chunks, questions).
# Never fewer than 10 questions (owner's rule), at most 20.
PRACTICE_SIZES = [(10, 10), (20, 15), (10**9, 20)]


def _topic_states(topics: List[str], attempts) -> List[dict]:
    """done/current/locked for one document's ordered topics, given that
    document's full quiz attempts (rows of PathService._full_attempts)."""
    best: dict = {}
    latest: dict = {}  # topic -> (created_at, pct)
    for row in attempts:
        if not row.total_questions:
            continue
        pct = row.correct_count / row.total_questions
        if row.topic not in best or pct > best[row.topic]:
            best[row.topic] = pct
        if row.topic not in latest or (row.created_at and row.created_at > latest[row.topic][0]):
            latest[row.topic] = (row.created_at, pct)

    out = []
    marked_current = False
    for t in topics:
        pct = best.get(t)
        recent_pct = latest[t][1] if t in latest else None
        done = pct is not None and pct >= COMPLETION_THRESHOLD
        if done:
            state = "done"
        elif not marked_current:
            state = "current"
            marked_current = True
        else:
            state = "locked"
        out.append({
            "topic": t,
            "state": state,
            "best_percent": round(pct * 100) if pct is not None else None,
            "recent_percent": round(recent_pct * 100) if recent_pct is not None else None,
        })
    return out


class PathService:
    def __init__(self, db: Session):
        self.db = db

    def _verify_subject(self, subject_id: UUID, user_id: UUID) -> Subject:
        subject = (
            self.db.query(Subject)
            .filter(Subject.id == subject_id, Subject.user_id == user_id)
            .first()
        )
        if not subject:
            raise HTTPException(status_code=404, detail="Không tìm thấy môn học")
        return subject

    def _verify_document(self, subject_id: UUID, user_id: UUID, document_id: UUID) -> Document:
        document = (
            self.db.query(Document)
            .filter(Document.id == document_id, Document.subject_id == subject_id, Document.user_id == user_id)
            .first()
        )
        if not document:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài liệu")
        return document

    async def document_topic_groups(self, subject_id: UUID, user_id: UUID) -> List[dict]:
        """One group per READY document that has topics, in upload order.
        Each group's done/current/locked state is computed only from quizzes
        scoped to THAT document (Quiz.document_id) - independent of every
        other document's group."""
        self._verify_subject(subject_id, user_id)
        documents = (
            self.db.query(Document)
            .filter(
                Document.user_id == user_id,
                Document.subject_id == subject_id,
                Document.status == DocumentStatus.READY,
            )
            .order_by(Document.created_at.asc())
            .all()
        )

        with_topics = [doc for doc in documents if doc.topics_json and json.loads(doc.topics_json)]
        attempts: dict = {}
        # One query for every document's attempts (not one per document).
        for row in self._full_attempts(user_id, [doc.id for doc in with_topics]) if with_topics else []:
            attempts.setdefault(row.document_id, []).append(row)

        groups: List[dict] = []
        for doc in documents:
            # Fast path only - never await the RAG+LLM round trip here (this
            # is on the hot path, loaded every time the Lộ trình tab opens).
            # A document whose topics aren't cached yet (new, or predates
            # this feature) is skipped THIS load and backfilled in the
            # background; it appears on the next load once that finishes.
            if doc.topics_json:
                topics = json.loads(doc.topics_json)
            else:
                start_topic_backfill(doc.id, user_id)
                continue
            if not topics:
                continue

            states = _topic_states(topics, attempts.get(doc.id, []))
            groups.append({"document_id": doc.id, "document_name": doc.filename, "topics": states})
        return groups

    def _full_attempts(self, user_id: UUID, document_ids: List[UUID]) -> list:
        """Every FULL quiz attempt of the user on these documents. A due-review
        / retry-wrong session submits just a few of the quiz's questions (see
        QuizSubmit.question_ids), and e.g. 1/1 right must not count as "100%,
        topic done"."""
        # Question count of each of this user's quizzes only.
        question_counts = (
            self.db.query(QuizQuestion.quiz_id, func.count(QuizQuestion.id).label("n"))
            .join(Quiz, Quiz.id == QuizQuestion.quiz_id)
            .filter(Quiz.user_id == user_id)
            .group_by(QuizQuestion.quiz_id)
            .subquery()
        )
        return (
            self.db.query(
                Quiz.document_id, Quiz.topic,
                QuizResult.correct_count, QuizResult.total_questions, QuizResult.created_at,
            )
            .join(QuizResult, QuizResult.quiz_id == Quiz.id)
            .join(question_counts, question_counts.c.quiz_id == Quiz.id)
            .filter(
                Quiz.document_id.in_(document_ids),
                QuizResult.user_id == user_id,
                QuizResult.total_questions >= question_counts.c.n,
            )
            .all()
        )

    def continue_topic(self, user_id: UUID, others: int = 3) -> dict:
        """What "Học tiếp" continues, across ALL of the user's subjects:
        `next` is the most recently studied document that still has a
        "current" topic, `others` up to `others` more such documents in the
        same order. "Studied" = a "Học" lesson opened (DocumentStudy) or a
        full quiz attempt on the document; never-studied documents come last,
        oldest upload first.

        `state` says why there is nothing to continue: "no_documents",
        "preparing" (a document is still being processed or split into
        topics) or "finished" (every topic done). A ready document whose
        topics were never computed gets them computed in the background, the
        same way the Lộ trình tab does."""
        documents = (
            self.db.query(Document)
            .filter(Document.user_id == user_id, Document.subject_id.isnot(None))
            .order_by(Document.created_at.asc())
            .all()
        )
        preparing = False
        roads = []
        for doc in documents:
            if doc.status == DocumentStatus.FAILED:
                continue
            if doc.status != DocumentStatus.READY:
                preparing = True
            elif doc.topics_json is None:
                preparing = True
                # Hôm nay is opened often: start_topic_backfill runs the (AI)
                # topic detection at most once per document every few minutes.
                start_topic_backfill(doc.id, user_id)
            elif json.loads(doc.topics_json):
                roads.append(doc)

        ids = [doc.id for doc in roads]
        studied = dict(
            self.db.query(DocumentStudy.document_id, DocumentStudy.last_studied_at)
            .filter(DocumentStudy.document_id.in_(ids))
            .all()
        ) if ids else {}
        attempts: dict = {}
        for row in self._full_attempts(user_id, ids) if ids else []:
            attempts.setdefault(row.document_id, []).append(row)
            if row.created_at and row.created_at > studied.get(row.document_id, datetime.min):
                studied[row.document_id] = row.created_at

        # A stable sort (also when reversed): never-studied documents keep
        # their upload order.
        roads.sort(key=lambda doc: studied.get(doc.id, datetime.min), reverse=True)
        found = []
        for doc in roads:
            states = _topic_states(json.loads(doc.topics_json), attempts.get(doc.id, []))
            current = next((item for item in states if item["state"] == "current"), None)
            if current:
                found.append({
                    "subject_id": doc.subject_id,
                    "document_id": doc.id,
                    "document_name": doc.filename,
                    "topic": current["topic"],
                    "topics": states,
                })
                if len(found) > others:
                    break

        if found:
            state = "ready"
        elif preparing:
            state = "preparing"
        elif roads:
            state = "finished"
        else:
            state = "no_documents"
        return {"next": found[0] if found else None, "others": found[1:], "state": state}

    def mark_studied(self, subject_id: UUID, user_id: UUID, document_id: UUID) -> None:
        """Remember that a "Học" lesson of this document was just opened."""
        self._verify_document(subject_id, user_id, document_id)
        for attempt in range(2):
            try:
                self.db.merge(DocumentStudy(document_id=document_id, last_studied_at=datetime.utcnow()))
                self.db.commit()
                return
            except IntegrityError:
                # Another request inserted the document's first row in between;
                # the second try updates it.
                self.db.rollback()
                if attempt:
                    raise

    async def _topic_row(self, subject_id: UUID, user_id: UUID, document_id: UUID, topic: str) -> Optional[dict]:
        for group in await self.document_topic_groups(subject_id, user_id):
            if group["document_id"] == document_id:
                return next((t for t in group["topics"] if t["topic"] == topic), None)
        return None

    async def start_practice(self, subject_id: UUID, user_id: UUID, document_id: UUID, topic: str, quiz_service: QuizService) -> Quiz:
        """Create the "Luyện tập" quiz for one (document, topic) Lộ trình
        entry - real server-side gating so a locked topic can't be
        practiced via a direct API call either, not just hidden in the UI.
        Free-scope practice (any topic, any time, no document tie) still
        goes through the ordinary "Tạo Quiz" dialog -> create_next_quiz
        directly, untouched by this check."""
        row = await self._topic_row(subject_id, user_id, document_id, topic)
        if not row or row["state"] == "locked":
            raise HTTPException(
                status_code=403,
                detail="Chủ đề này đang bị khóa — hãy hoàn thành chủ đề trước trong cùng tài liệu, hoặc dùng \"Tạo Quiz\" để ôn tự do.",
            )
        return await quiz_service.create_next_quiz(
            user_id, subject_id, topic=topic, document_id=document_id, all_knowledge=False,
            num_questions=await self.practice_question_count(user_id, document_id, topic),
            difficulty="medium",
        )

    async def practice_question_count(self, user_id: UUID, document_id: UUID, topic: str) -> int:
        """How many questions a Lộ trình practice quiz gets: by how much of
        the document is about the topic (chunks of ~500 characters, 4-5 a
        page, scoring at least the usual relevance cutoff). At least 10."""
        results = await RAGPipeline().search_documents(
            topic, user_id, [document_id], limit=30, score_threshold=settings.rag_score_threshold,
        )
        for most, count in PRACTICE_SIZES:
            if len(results) <= most:
                return count
        return PRACTICE_SIZES[-1][1]

    async def get_or_create_lesson(self, subject_id: UUID, user_id: UUID, document_id: UUID, topic: str) -> TopicLesson:
        """Cached "Học" content for one (document, topic) pair: an AI summary
        grounded ONLY in that document's own content, plus the source
        excerpts it used. Generated once and reused - see TopicLesson."""
        document = self._verify_document(subject_id, user_id, document_id)
        existing = (
            self.db.query(TopicLesson)
            .filter(TopicLesson.document_id == document_id, TopicLesson.topic == topic)
            .first()
        )
        if existing:
            return existing

        subject = self._verify_subject(subject_id, user_id)
        excerpts: List[dict] = []
        context = ""
        rag = RAGPipeline()
        # No fixed top-N: cosine score has no natural "this many exist" cutoff
        # of its own, so a fixed limit either pads with barely-related chunks
        # (a narrow topic) or hides genuinely relevant ones (a broad topic).
        # score_threshold is the real cutoff; `limit=30` is just a sanity cap.
        # The cutoff is settings.rag_score_threshold (shared with chat and the
        # reading view; depends on the embedding model).
        results = await rag.search_documents(
            query=topic, user_id=user_id, document_ids=[document.id], limit=30, score_threshold=settings.rag_score_threshold,
        )
        context = rag.build_context(topic, results)
        for r in results:
            page = rag._page_of(r)
            # Skip chunks with no resolvable page for DISPLAY only - no page
            # means no slide image can be shown (see ExcerptPage), so keeping
            # them just repeated the filename with nothing useful under it.
            # `context` above (what the AI summary is grounded in) still uses
            # every thresholded result, page or not.
            if not page:
                continue
            excerpts.append({
                "document_name": r.get("document_name") or document.filename,
                "page": page,
                "content": r.get("content") or "",
            })

        summary = await llm_manager.summarize_topic(subject.name, topic, context or None)

        def _new_lesson() -> TopicLesson:
            return TopicLesson(
                document_id=document_id,
                topic=topic,
                summary=summary,
                excerpts_json=json.dumps(excerpts, ensure_ascii=False),
            )

        lesson = _new_lesson()
        try:
            self.db.add(lesson)
            self.db.commit()
        except OperationalError:
            # Neon's pooler can silently drop an idle DB connection while the
            # slow RAG search + LLM summary call above were running (this
            # session held it open the whole time) - pool_pre_ping only
            # re-validates a connection at CHECKOUT, not mid-request, so a
            # connection that died in between isn't caught until this write.
            # One retry, with a fresh object, gets a new pre_ping-validated
            # connection and almost always succeeds.
            self.db.rollback()
            lesson = _new_lesson()
            self.db.add(lesson)
            self.db.commit()
        except IntegrityError:
            # A concurrent request (e.g. the same topic open in two tabs)
            # generated and saved this lesson first - use that one.
            self.db.rollback()
            return (
                self.db.query(TopicLesson)
                .filter(TopicLesson.document_id == document_id, TopicLesson.topic == topic)
                .one()
            )
        self.db.refresh(lesson)
        return lesson

    def get_or_create_topic_conversation(
        self, subject_id: UUID, user_id: UUID, document_id: UUID, topic: str
    ) -> Conversation:
        """The ONE conversation for this user's (document, topic) Q&A in the
        "Học" screen - found by those exact tags, or created the first time.
        Reusing the same row (not a new one per visit) is what lets "Hỏi
        thêm AI" continue the same conversation across every reopen, on any
        device (this is a real DB row, not browser-local state)."""
        self._verify_document(subject_id, user_id, document_id)
        existing = (
            self.db.query(Conversation)
            .filter(
                Conversation.user_id == user_id,
                Conversation.document_id == document_id,
                Conversation.topic == topic,
            )
            .first()
        )
        if existing:
            return existing
        conversation = Conversation(
            user_id=user_id,
            subject_id=subject_id,
            document_id=document_id,
            topic=topic,
            title=f"Học: {topic}",
        )
        self.db.add(conversation)
        self.db.commit()
        self.db.refresh(conversation)
        return conversation

    def get_topic_chat_history(
        self, subject_id: UUID, user_id: UUID, document_id: UUID, topic: str
    ) -> List[Message]:
        """Past Q&A for this (document, topic), oldest first - empty when
        nothing has been asked about it yet (no conversation created so far)."""
        self._verify_document(subject_id, user_id, document_id)
        conversation = (
            self.db.query(Conversation)
            .filter(
                Conversation.user_id == user_id,
                Conversation.document_id == document_id,
                Conversation.topic == topic,
            )
            .first()
        )
        return conversation.messages if conversation else []
