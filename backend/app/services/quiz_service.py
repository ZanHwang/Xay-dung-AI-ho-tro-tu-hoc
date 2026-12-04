import asyncio
import json
import logging
import random
import re
from datetime import datetime, timedelta
from typing import List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import case, desc, func
from sqlalchemy.orm import Session, selectinload

from app.ai.errors import AIAccountError
from app.ai.llm import llm_manager
from app.ai.qdrant_store import qdrant_store
from app.ai.rag import RAGPipeline
from app.models import Quiz, QuizAnswer, QuizDifficulty, QuizQuestion, QuizResult, Subject, Document, DocumentStatus, Review
from app.schemas.quiz import QuizSubmit
from app.config import settings
from app.utils.dates import now_hcm
from app.services.forgetting import recall, review_interval
from app.services.near_duplicate import is_repeat


def _correct_text(options_json, correct: Optional[int]) -> Optional[str]:
    """A stored question's correct option as text (None when unreadable)."""
    try:
        options = json.loads(options_json) if isinstance(options_json, str) else list(options_json or [])
        return str(options[correct]) if correct is not None and 0 <= correct < len(options) else None
    except (ValueError, TypeError, IndexError):
        return None

logger = logging.getLogger(__name__)

# Material for one quiz on a topic: this many best-matching chunks (~500
# characters each, 4-5 per page).
TOPIC_CONTEXT_CHUNKS = 12
# "Tổng hợp": runs of this many consecutive chunks, spread over the material.
SPREAD_RUN = 3
# Topic detection reads a whole document in parts of at most this many
# characters, this many parts at a time; the list is capped only as a
# guard against a runaway reply.
TOPIC_PART_CHARS = 40000
TOPIC_PARALLEL = 4
TOPIC_SAFETY_CAP = 60

# Spaced-repetition ladder (one scale shared by both outcomes): a correct
# answer advances one stage; a wrong answer at ANY stage drops back to stage 0.
# Past the last stage, further correct answers just stay at 30 days.
REVIEW_SCHEDULE = [
    timedelta(hours=1), timedelta(hours=4), timedelta(hours=24),
    timedelta(days=3), timedelta(days=7), timedelta(days=14), timedelta(days=30),
]


# The generator puts the right answer mostly first: measured 02/12/2026
# (grading_eval/quiz_verifier.py) A 27, B 9, C 11, D 1 times out of 48 -
# always guessing "A" passed more than half. Checked questions are shuffled.
# An option that points at other options ("Cả A và B", "Tất cả các đáp án
# trên") depends on the order: such a question keeps its order. Option
# letters count only in capitals and next to a word that names an option or
# another letter: a lone a, b, c, A or D is a variable in a formula
# ("F = ma", "ax² + bx + c = 0"), and matching those kept 17 of 48 measured
# questions unshuffled (04/12/2026, M13).
_OPTION_WORD = r"(?:đáp án|phương án|lựa chọn|câu|ý|trường hợp|khẳng định|nhận định)"
_LETTER = r"(?-i:[A-D])"
_POSITIONAL_OPTION = re.compile(
    "|".join((
        rf"\b{_OPTION_WORD}\s+{_LETTER}\b",                       # "đáp án A", "phương án B"
        rf"\b{_LETTER}\s*(?:,|và|hoặc|lẫn)\s*{_LETTER}\b",          # "A và B", "A, C"
        rf"\b{_OPTION_WORD}\s+(?:nêu\s+|kể\s+)?trên\b",             # "các đáp án trên"
        r"\b(?:tất cả|cả hai|cả ba|cả bốn)\b.*\btrên\b",            # "tất cả các trường hợp trên"
        r"\bđều\s+(?:đúng|sai)\b",                                  # "cả hai đều sai"
        rf"\bkhông\s+(?:có\s+)?{_OPTION_WORD}\s+nào\b",            # "không có đáp án nào đúng"
    )),
    re.IGNORECASE,
)
_LETTER_REFERENCE = re.compile(rf"\b(đáp án|phương án|lựa chọn|chọn)\s+({_LETTER})\b", re.IGNORECASE)
_SHUFFLE = random.Random()


def shuffle_options(question: dict, rng: random.Random = _SHUFFLE) -> dict:
    """The question with its options in a random order: correct_answer and
    the letters named in the explanation ("đáp án B") follow their option."""
    options = question["options"]
    if len(options) < 2 or any(_POSITIONAL_OPTION.search(str(option)) for option in options):
        return question
    order = list(range(len(options)))  # order[new position] = old position
    rng.shuffle(order)
    new_of_old = {old: new for new, old in enumerate(order)}

    def follow(match):
        old = ord(match.group(2).upper()) - ord("A")
        if old >= len(options):
            return match.group(0)
        return f"{match.group(1)} {chr(ord('A') + new_of_old[old])}"

    explanation = question.get("explanation")
    return {
        **question,
        "options": [options[old] for old in order],
        "correct_answer": new_of_old[question["correct_answer"]],
        "explanation": _LETTER_REFERENCE.sub(follow, explanation) if explanation else explanation,
    }


class QuizService:
    def __init__(self, db: Session):
        self.db = db

    def _verify_subject_ownership(self, subject_id: UUID, user_id: UUID) -> Subject:
        """Verify user owns the subject."""
        subject = (
            self.db.query(Subject)
            .filter(Subject.id == subject_id, Subject.user_id == user_id)
            .first()
        )
        if not subject:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy môn học."
            )
        return subject

    def get_quizzes_by_user(
        self, user_id: UUID, subject_id: Optional[UUID] = None,
        limit: int = 50, offset: int = 0, with_questions: bool = False,
        since: Optional[datetime] = None,
    ) -> Tuple[List[Quiz], int]:
        """Get all quizzes for a user (`with_questions`: their questions
        loaded in the same go, one extra query for all of them; `since`: only
        those created after it)."""
        query = self.db.query(Quiz).filter(Quiz.user_id == user_id)
        if since is not None:
            query = query.filter(Quiz.created_at > since)

        if subject_id:
            query = query.filter(Quiz.subject_id == subject_id)

        total = query.count()
        if with_questions:
            query = query.options(selectinload(Quiz.questions))
        quizzes = query.order_by(desc(Quiz.created_at)).offset(offset).limit(limit).all()
        return quizzes, total

    def get_quiz_by_id(self, quiz_id: UUID, user_id: UUID) -> Optional[Quiz]:
        """Get a quiz by ID, ensuring user ownership."""
        return (
            self.db.query(Quiz)
            .filter(Quiz.id == quiz_id, Quiz.user_id == user_id)
            .first()
        )

    def delete_quiz(self, quiz_id: UUID, user_id: UUID) -> bool:
        """Delete a quiz (and its questions/results via cascade). Returns
        False if it doesn't exist or isn't owned by this user."""
        quiz = self.get_quiz_by_id(quiz_id, user_id)
        if not quiz:
            return False
        self.db.delete(quiz)
        self.db.commit()
        return True

    def rename_quiz(self, quiz_id: UUID, user_id: UUID, title: str) -> Optional[Quiz]:
        """Rename a quiz. Returns None if it doesn't exist or isn't owned by
        this user."""
        quiz = self.get_quiz_by_id(quiz_id, user_id)
        if not quiz:
            return None
        quiz.title = title
        self.db.commit()
        self.db.refresh(quiz)
        return quiz

    def submit_quiz(
        self, quiz_id: UUID, user_id: UUID, data: QuizSubmit
    ) -> QuizResult:
        """Submit quiz answers and calculate results."""
        quiz = self.get_quiz_by_id(quiz_id, user_id)
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy bài quiz."
            )

        # All questions of the quiz, or only the given subset (a review/
        # retry-wrong session covering just some of them - see
        # QuizSubmit.question_ids) - the quiz's OTHER questions are left
        # completely untouched by this submission either way.
        questions_query = self.db.query(QuizQuestion).filter(QuizQuestion.quiz_id == quiz_id)
        if data.question_ids:
            questions_query = questions_query.filter(QuizQuestion.id.in_(data.question_ids))
        questions = questions_query.all()

        if len(data.answers) > len(questions):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Số câu trả lời nhiều hơn số câu hỏi."
            )

        # Validate every answer BEFORE writing anything - a bad answer must
        # reject the whole submission, not get silently dropped after some
        # rows are already queued for insert.
        by_id = {question.id: question for question in questions}
        answered_questions = {a.question_id: a for a in data.answers}
        if len(answered_questions) != len(data.answers):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Có câu được trả lời hai lần.")
        for answer_data in data.answers:
            question = by_id.get(answer_data.question_id)
            if question is None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Câu hỏi không thuộc bài quiz này.")
            options = json.loads(question.options) if isinstance(question.options, str) else question.options
            if not 0 <= answer_data.selected_answer < len(options):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Phương án trả lời không hợp lệ.")

        # Create quiz result. Not committed yet - flush only assigns result.id
        # (needed as the FK on QuizAnswer below) without making the write
        # durable, so a half-graded submission never survives a mid-way
        # failure as a dangling zero-score result; the whole thing commits as
        # one transaction at the end instead.
        correct_count = 0
        result = QuizResult(
            user_id=user_id,
            quiz_id=quiz_id,
            total_questions=len(questions),
            correct_count=0,
            score=0
        )
        self.db.add(result)
        self.db.flush()

        # Grade each answer
        for answer_data in data.answers:
            question = by_id[answer_data.question_id]

            is_correct = answer_data.selected_answer == question.correct_answer
            if is_correct:
                correct_count += 1

            # Create answer record
            answer = QuizAnswer(
                quiz_result_id=result.id,
                question_id=question.id,
                selected_answer=answer_data.selected_answer,
                is_correct=is_correct,
                time_spent=data.time_spent // len(data.answers) if data.time_spent else None,
                used_hint=False
            )
            self.db.add(answer)

        # Handle unanswered questions (create records with is_correct=False)
        review_pairs = []
        for question in questions:
            if question.id not in answered_questions:
                answer = QuizAnswer(
                    quiz_result_id=result.id,
                    question_id=question.id,
                    selected_answer=None,
                    is_correct=False,
                    time_spent=None,
                    used_hint=False
                )
                self.db.add(answer)
                review_pairs.append((question, False))

        # Schedule spaced reviews for the questions that were answered (see
        # REVIEW_SCHEDULE).
        for answer_data in data.answers:
            question = by_id[answer_data.question_id]
            review_pairs.append((question, answer_data.selected_answer == question.correct_answer))
        self._schedule_reviews(user_id, review_pairs)

        # Update result. Skipped questions count as incorrect (denominator is
        # the full question count, not just how many were answered) -
        # matches the frontend's own grading (quiz-engine.ts::gradeQuiz).
        result.correct_count = correct_count
        result.score = (correct_count / len(questions) * 100) if questions else 0

        self.db.commit()
        self.db.refresh(result)

        return result

    def _answer_history(self, user_id: UUID, question_ids: list) -> dict:
        """Every answer this learner gave to each question, as (time, right?)
        oldest first - the answers being submitted now included."""
        self.db.flush()
        rows = (
            self.db.query(QuizAnswer.question_id, QuizAnswer.created_at, QuizAnswer.is_correct)
            .join(QuizResult, QuizResult.id == QuizAnswer.quiz_result_id)
            .filter(QuizResult.user_id == user_id, QuizAnswer.question_id.in_(question_ids))
            .order_by(QuizAnswer.created_at)
            .all()
        )
        history: dict = {}
        for question_id, created_at, is_correct in rows:
            history.setdefault(question_id, []).append((created_at or datetime.utcnow(), bool(is_correct)))
        return history

    def mastery(self, user_id: UUID, subject_id: Optional[UUID] = None) -> list:
        """Mức nắm chủ đề (H10): for each topic, the mean chance (forgetting
        model) that the learner still recalls its questions now, weakest first."""
        query = (
            self.db.query(Review, QuizQuestion.topic)
            .join(QuizQuestion, QuizQuestion.id == Review.question_id)
            .filter(Review.user_id == user_id)
        )
        if subject_id is not None:
            query = query.join(Quiz, Quiz.id == QuizQuestion.quiz_id).filter(Quiz.subject_id == subject_id)
        rows = query.all()
        if not rows:
            return []
        history = self._answer_history(user_id, [review.question_id for review, _ in rows])
        now = now_hcm()
        topics: dict = {}
        for review, topic in rows:
            # no stored answers (older data): the review row's last answer;
            # updated_at / created_at are UTC (datetime.utcnow), unlike next_review
            answers = history.get(review.question_id) or [
                (review.updated_at or review.created_at or datetime.utcnow(), bool(review.last_correct))]
            item = topics.setdefault((topic or "Chưa có chủ đề").strip(), {"recall": [], "due": 0})
            item["recall"].append(recall(answers))
            item["due"] += 1 if review.next_review <= now else 0
        out = [{
            "topic": topic, "mastery": round(sum(v["recall"]) / len(v["recall"]), 3),
            "questions": len(v["recall"]), "due": v["due"],
        } for topic, v in topics.items()]
        return sorted(out, key=lambda item: (item["mastery"], item["topic"]))

    def _schedule_reviews(self, user_id: UUID, pairs: List[Tuple[QuizQuestion, bool]]) -> None:
        """Spaced-repetition schedule (graduated ladder - see REVIEW_SCHEDULE):
        a correct answer advances one stage, a wrong answer at ANY stage resets
        to stage 0. One row per (question, user) - a review/retry-wrong
        session answers the quiz's own ORIGINAL questions directly (no copies
        involved, see QuizSubmit.question_ids), so this always updates the
        right schedule.

        A correct answer only advances the stage when it's actually due
        (`now >= next_review`) - answering correctly again before that (e.g.
        retaking the same quiz right away) doesn't prove real retention, so
        it leaves stage/next_review untouched instead of "cheating" a jump to
        a longer interval. A wrong answer always resets to stage 0 regardless
        of timing - that's real signal whenever it happens.

        Dedup by question id first, then fetch every existing Review row for
        this user+question set in ONE query - a quiz can have up to 50
        questions now, and doing this per-question (1 SELECT each) was 50
        round-trips to Neon, a big chunk of the delay users felt on submit.
        """
        now = now_hcm()
        by_question: dict = {}
        for question, is_correct in pairs:
            by_question[question.id] = is_correct

        if not by_question:
            return

        existing = {
            row.question_id: row
            for row in self.db.query(Review).filter(
                Review.user_id == user_id,
                Review.question_id.in_(by_question.keys()),
            ).all()
        }

        last_stage = len(REVIEW_SCHEDULE) - 1
        # G 5.2: with FSRS the wait comes from this learner's answers to the
        # question and when they were given (this answer included);
        # "ladder" keeps the fixed ladder.
        history = self._answer_history(user_id, list(by_question)) if settings.review_model == "fsrs" else {}

        def wait(question_id, stage: int) -> timedelta:
            if question_id in history:
                return review_interval(history[question_id])
            return REVIEW_SCHEDULE[stage]

        for question_id, is_correct in by_question.items():
            row = existing.get(question_id)
            if not row:
                self.db.add(Review(
                    question_id=question_id,
                    user_id=user_id,
                    next_review=now + wait(question_id, 0),
                    stage=0,
                    last_correct=is_correct,
                ))
                continue
            row.last_correct = is_correct
            if not is_correct:
                row.stage = 0
                row.next_review = now + wait(question_id, 0)
            elif now >= row.next_review:
                row.stage = min(row.stage + 1, last_stage)
                row.next_review = now + wait(question_id, row.stage)
            # else: correct but tested early - leave stage/next_review as is.
        self.db.commit()

    # ------------------------------------------------------------------
    # Due-review: questions whose spaced-repetition date has come - a
    # read-only view of the ORIGINAL quiz's own questions, never a new Quiz.
    # Submitting it posts back to the same quiz_id with QuizSubmit.question_ids
    # set to just this subset (see routers/quizzes.py's /submit).
    # ------------------------------------------------------------------

    def get_due_questions(self, user_id: UUID, quiz_id: UUID) -> Tuple[Quiz, List[QuizQuestion]]:
        """The given quiz's own questions whose review date has come due (see
        REVIEW_SCHEDULE), returned alongside the quiz itself WITHOUT touching
        its real `questions` relationship (reassigning that would make
        SQLAlchemy's cascade="all, delete-orphan" delete the other questions
        for real on the next flush). 404 when the quiz doesn't exist/isn't the
        user's, or nothing of it is due yet."""
        quiz = self.get_quiz_by_id(quiz_id, user_id)
        if not quiz:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài quiz.")
        now = now_hcm()
        due_question_ids = {
            row.question_id
            for row in (
                self.db.query(Review)
                .join(QuizQuestion, QuizQuestion.id == Review.question_id)
                .filter(
                    Review.user_id == user_id,
                    Review.next_review <= now,
                    QuizQuestion.quiz_id == quiz_id,
                )
                .all()
            )
        }
        due_questions = [q for q in quiz.questions if q.id in due_question_ids]
        if not due_questions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chưa có câu hỏi nào đến hạn ôn tập.",
            )
        return quiz, due_questions

    def get_quiz_result(
        self, quiz_id: UUID, result_id: UUID, user_id: UUID
    ) -> Optional[QuizResult]:
        """Get quiz result with answers."""
        result = (
            self.db.query(QuizResult)
            .filter(
                QuizResult.id == result_id,
                QuizResult.quiz_id == quiz_id,
                QuizResult.user_id == user_id
            )
            .first()
        )
        return result

    def get_quiz_results_by_user(
        self, user_id: UUID, quiz_id: Optional[UUID] = None,
        limit: int = 50, offset: int = 0, since: Optional[datetime] = None,
    ) -> Tuple[List[QuizResult], int]:
        """Get quiz history for a user (`since`: only results after it)."""
        query = self.db.query(QuizResult).filter(QuizResult.user_id == user_id)
        if since is not None:
            query = query.filter(QuizResult.created_at > since)

        if quiz_id:
            query = query.filter(QuizResult.quiz_id == quiz_id)

        total = query.count()
        # Each result's answers and their questions in two extra queries for
        # the whole page, instead of one per result and one per answer.
        results = (
            query.options(selectinload(QuizResult.answers).selectinload(QuizAnswer.question))
            .order_by(desc(QuizResult.created_at)).offset(offset).limit(limit).all()
        )
        return results, total

    # ------------------------------------------------------------------
    # Retry-wrong: a read-only view of the questions failed in one past
    # result - never a new Quiz (same reasoning as get_due_questions above).
    # ------------------------------------------------------------------

    def get_wrong_questions(self, user_id: UUID, result_id: UUID) -> Tuple[Quiz, List[QuizQuestion]]:
        """The ORIGINAL quiz of the given result, alongside just the
        questions the user FAILED in it. 404 when there is nothing to retry."""
        result = (
            self.db.query(QuizResult)
            .filter(QuizResult.id == result_id, QuizResult.user_id == user_id)
            .first()
        )
        if not result:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy kết quả làm bài.",
            )
        wrong_questions = [a.question for a in result.answers if not a.is_correct and a.question]
        if not wrong_questions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Bài này không có câu sai để làm lại.",
            )
        if not result.quiz:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài quiz.")
        return result.quiz, wrong_questions

    # ------------------------------------------------------------------
    # Quiz creation: AI questions from the learner's OWN documents, checked
    # by the AI, never repeating the learner's recent questions.
    # ------------------------------------------------------------------

    def _ready_document_ids(self, user_id: UUID, subject_id: UUID) -> List[UUID]:
        return [
            row[0]
            for row in self.db.query(Document.id).filter(
                Document.user_id == user_id,
                Document.subject_id == subject_id,
                Document.status == DocumentStatus.READY,
            ).all()
        ]

    async def _quiz_context(
        self,
        user_id: UUID,
        document_ids: List[UUID],
        topic: Optional[str],
        count: int,
    ) -> str:
        """The material one quiz is written from - looked up ONCE per quiz.

        - a topic: the document chunks that best match the topic itself (no
          score cutoff - the best chunks of the learner's own documents are
          the material even when their scores are modest);
        - no topic ("Tổng hợp"): small runs of consecutive chunks picked at
          random from all over the documents, so one quiz samples the whole
          material and the next quiz other parts of it;
        - no documents: "" (general knowledge of the subject).
        """
        if not document_ids:
            return ""
        rag = RAGPipeline()
        if topic:
            results = await rag.search_documents(topic, user_id, document_ids, limit=TOPIC_CONTEXT_CHUNKS)
            return rag.build_context(topic, results)
        chunks: List[dict] = []
        for document_id in document_ids:
            chunks.extend(await qdrant_store.document_chunks(user_id, document_id))
        return rag.build_context("tổng hợp", _spread_sample(chunks, count))

    async def create_next_quiz(
        self,
        user_id: UUID,
        subject_id: UUID,
        topic: Optional[str] = None,
        all_knowledge: bool = False,
        num_questions: int = 5,
        difficulty="medium",
        document_id: Optional[UUID] = None,
    ) -> Quiz:
        """Create the next quiz for a subject: fresh AI questions written from
        the learner's own material (see _quiz_context), checked by the AI,
        none repeating a question of the learner's 5 most recent quizzes of
        this subject. `document_id` (a Lộ trình topic of one document) narrows
        the material to that document."""
        subject = self._verify_subject_ownership(subject_id, user_id)
        topic = topic.strip() if (topic and not all_knowledge) else None

        recent = [
            q
            for quiz in (
                self.db.query(Quiz)
                .options(selectinload(Quiz.questions))
                .filter(Quiz.user_id == user_id, Quiz.subject_id == subject_id)
                .order_by(desc(Quiz.created_at))
                .limit(5)
                .all()
            )
            for q in quiz.questions
            if q.question_text
        ]
        seen = {q.question_text for q in recent}
        # G 5.1: (question, correct answer) of those, for the near-repeat check
        earlier = [(q.question_text, _correct_text(q.options, q.correct_answer)) for q in recent]

        document_ids = [document_id] if document_id else self._ready_document_ids(user_id, subject_id)
        context = await self._quiz_context(user_id, document_ids, topic, num_questions)

        # A round can fall short (fewer proposals than asked, some rejected by
        # the check): a few more rounds ask for just what is still missing,
        # excluding everything already proposed. A round that yields nothing
        # ends it - the material has no more to give.
        pool: List[dict] = []
        exclude = set(seen)
        for _ in range(3):
            remaining = num_questions - len(pool)
            if remaining <= 0:
                break
            fresh = await self._generate_verified_ai_questions(
                subject, topic, remaining, difficulty, exclude, context, earlier,
            )
            if not fresh:
                break
            pool.extend(fresh)
            exclude |= {q["question_text"] for q in fresh}
            earlier += [(q["question_text"], q["options"][q["correct_answer"]]) for q in fresh]

        chosen = pool[:num_questions]
        if not chosen:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chưa tạo được câu hỏi cho phạm vi này. Bạn thử lại sau ít phút, hoặc chọn phạm vi khác.",
            )

        try:
            diff = QuizDifficulty(difficulty) if not hasattr(difficulty, "value") else difficulty
        except ValueError:
            diff = QuizDifficulty.MEDIUM

        # Repeated quizzes of the same scope ("Tổng hợp", or a given topic)
        # get a running number instead of identical titles. Counted by the
        # `topic` column itself (exact match), not a title LIKE pattern.
        label = topic or "Tổng hợp"
        existing_count = (
            self.db.query(Quiz)
            .filter(Quiz.user_id == user_id, Quiz.subject_id == subject_id, Quiz.topic == topic)
            .count()
        )
        quiz = Quiz(
            user_id=user_id,
            subject_id=subject_id,
            document_id=document_id,
            title=f"{label} - Bài số {existing_count + 1}",
            # Lộ trình (path_service.document_topic_groups) counts quizzes
            # toward a (document, topic) pair by these two columns. NULL for
            # "Tổng hợp" - it counts toward no one topic.
            topic=topic,
            difficulty=diff,
            source="ai",
        )
        self.db.add(quiz)
        self.db.flush()
        for q in chosen:
            self.db.add(QuizQuestion(
                quiz_id=quiz.id,
                question_text=q["question_text"],
                options=json.dumps(q["options"], ensure_ascii=False),
                correct_answer=q["correct_answer"],
                explanation=q["explanation"],
                topic=topic,
            ))
        self.db.commit()
        self.db.refresh(quiz)
        return quiz

    async def _generate_verified_ai_questions(
        self,
        subject: Subject,
        topic: Optional[str],
        count: int,
        difficulty,
        seen_texts: set,
        context: str,
        earlier: Optional[List[Tuple[str, Optional[str]]]] = None,
    ) -> List[dict]:
        """`count` NEW questions for the subject (narrowed to `topic` when
        given), written from `context` when there is one. The whole set is
        checked by the AI in ONE call; only questions it confirms are kept."""
        diff_val = difficulty.value if hasattr(difficulty, "value") else str(difficulty)
        generated = await llm_manager.generate_quiz(
            topic=(topic or ("toàn bộ kiến thức của môn " + subject.name)),
            # Over-generate: the check (a strict judge) turns down about a quarter.
            num_questions=count + max(2, (count * 2 + 4) // 5),
            difficulty=diff_val,
            context=context,
            subject=subject.name,
            excluded=list(seen_texts)[:20],
        )

        candidates: List[dict] = []
        for q in generated or []:
            if not isinstance(q, dict):
                continue
            text = (q.get("question_text") or "").strip()
            options = [str(o) for o in (q.get("options") or [])[:4]]
            if not text or len(options) < 2 or text in seen_texts or any(c["question_text"] == text for c in candidates):
                continue
            correct = self._normalize_correct(q.get("correct_answer", 0), len(options))
            # G 5.1: the same question in other words (same correct answer) -
            # dropped before the paid check
            known = list(earlier or []) + [(c["question_text"], c["options"][c["correct_answer"]]) for c in candidates]
            if is_repeat(text, options[correct], known):
                continue
            candidates.append({
                "question_text": text,
                "options": options,
                "correct_answer": correct,
                "explanation": (q.get("explanation") or "").strip() or None,
            })
        if not candidates:
            return []
        verdicts = await llm_manager.verify_quiz_questions(subject.name, topic, candidates, context)
        return [shuffle_options(q) for q, verdict in zip(candidates, verdicts) if verdict.get("ok")][:count]

    @staticmethod
    def _normalize_correct(raw: int, option_count: int) -> int:
        """Accept a correct-answer given as an index or a letter (A/B/C/D)."""
        letters = ["A", "B", "C", "D"]
        if isinstance(raw, str) and raw.strip().upper() in letters:
            index = letters.index(raw.strip().upper())
            return index if index < option_count else 0
        if isinstance(raw, int) and 0 <= raw < option_count:
            return raw
        return 0

    # ------------------------------------------------------------------
    # Lộ trình topics of one document
    # ------------------------------------------------------------------

    async def detect_document_topics(self, user_id: UUID, document: Document, subject_name: str) -> List[str]:
        """The topics one document covers, read from ALL of it: its chunks in
        page order, grouped into parts of at most TOPIC_PART_CHARS characters;
        the AI lists each part's topics (TOPIC_PARALLEL parts at a time), then
        one call edits them into the final list (duplicates merged, umbrella
        titles and crumbs folded in, learn-this-before-that order). No fixed
        number of topics - TOPIC_SAFETY_CAP only guards against a runaway list."""
        chunks = await qdrant_store.document_chunks(user_id, document.id)
        parts: List[List[str]] = [[]]
        size = 0
        previous = ""
        for chunk in chunks:
            # G 4.1: only what the chunk adds to the one before it (chunks
            # overlap: ~20% of the text was sent twice)
            raw = chunk["content"]
            content = RAGPipeline.new_part(previous, raw).strip() if previous else raw.strip()
            previous = raw
            if not content:
                continue
            if parts[-1] and size + len(content) > TOPIC_PART_CHARS:
                parts.append([])
                size = 0
            parts[-1].append(content)
            size += len(content)
        parts = [part for part in parts if part]
        if not parts:
            return []
        limit = asyncio.Semaphore(TOPIC_PARALLEL)

        async def topics_of(index: int, part: List[str]) -> List[str]:
            async with limit:
                return await llm_manager.list_topics(subject_name, "\n".join(part), index, len(parts))

        lists = await asyncio.gather(*(topics_of(i, part) for i, part in enumerate(parts, 1)))
        # Always edited once more (also a one-part document): duplicates and
        # near-duplicates merged, umbrella titles and crumbs folded in.
        topics = await llm_manager.merge_topics(subject_name, list(lists), pages=_page_count(chunks))
        return topics[:TOPIC_SAFETY_CAP]

    async def ensure_document_topics(self, user_id: UUID, document: Document) -> List[str]:
        """Topics for exactly this one document, detected once and cached on
        Document.topics_json (each document has its own independent Lộ
        trình). A document that already has topics keeps them - progress is
        recorded per topic name."""
        if document.topics_json:
            return json.loads(document.topics_json)
        if document.status != DocumentStatus.READY or not document.subject_id:
            return []
        subject = self.db.query(Subject).filter(Subject.id == document.subject_id).first()
        if not subject:
            return []
        topics = await self.detect_document_topics(user_id, document, subject.name)
        # "[]" is cached too: a document the AI finds nothing in is not
        # retried on every visit.
        document.topics_json = json.dumps(topics, ensure_ascii=False)
        self.db.commit()
        return topics


_PAGE_MARKER = re.compile(r"\[Trang (\d+)\]")


def _page_count(chunks: List[dict]) -> Optional[int]:
    """How many pages a document's chunks cover (their "[Trang N]" markers)."""
    pages = {int(n) for chunk in chunks for n in _PAGE_MARKER.findall(chunk.get("content") or "")}
    return len(pages) or None


def _spread_sample(chunks: List[dict], count: int) -> List[dict]:
    """Runs of SPREAD_RUN consecutive chunks, one picked at random inside each
    of several equal slices of the material - enough text for `count`
    questions, taken from all over it rather than from its first pages."""
    if not chunks:
        return []
    wanted = min(len(chunks), max(TOPIC_CONTEXT_CHUNKS, 2 * count))
    runs = max(1, -(-wanted // SPREAD_RUN))
    slice_size = len(chunks) / runs
    picked: List[dict] = []
    for run in range(runs):
        lo = int(run * slice_size)
        hi = max(lo, int((run + 1) * slice_size) - SPREAD_RUN)
        start = random.randint(lo, hi) if hi > lo else lo
        picked.extend(chunks[start:start + SPREAD_RUN])
    return picked[:wanted]


# Topic detection is an AI call, and the pages that trigger it (the documents
# list, polled every few seconds while a file is processed; Lộ trình; Hôm nay)
# load often. Per document: never two runs at once, and a new run at most once
# every TOPIC_RETRY_SECONDS (a run that found nothing caches "[]" and is not
# retried at all - see ensure_document_topics). When the AI account itself
# cannot serve (no quota, bad key), no new run starts until the server
# restarts or someone presses "Tìm lại chủ đề": every one would fail the same way.
TOPIC_RETRY_SECONDS = 600
_topic_running: set = set()
_topic_started: dict = {}
_topic_account_blocked: Optional[str] = None
# Why the last run for a document failed, for the Lộ trình tab (kept in this
# process only: after a restart the document is simply tried again).
_topic_errors: dict = {}
TOPIC_FAILED = "AI chưa tìm được chủ đề cho tài liệu này (lỗi tạm thời). Bạn bấm Tìm lại chủ đề nhé."


def topic_state(document: Document) -> tuple:
    """(status, error) of a document's topic list, for the Lộ trình tab:
    "ready" (has topics), "empty" (the AI found none), "pending" (the document
    is still processing, or its topics are being looked for) or "failed"
    (with the reason - an AI account problem stops every run until retried)."""
    if document.topics_json:
        return ("ready", None) if json.loads(document.topics_json) else ("empty", None)
    if document.status != DocumentStatus.READY or document.id in _topic_running:
        return "pending", None
    if document.id in _topic_errors:
        return "failed", _topic_errors[document.id]
    if _topic_account_blocked:
        return "failed", _topic_account_blocked
    return "pending", None


def retry_topics(document: Document, user_id: UUID) -> None:
    """The user asked to look for topics again ("Tìm lại chủ đề"): forget the
    last failure, the waiting time and an AI-account stop (it may have been
    topped up), and start a new run. A document whose AI found nothing gets
    another try too."""
    global _topic_account_blocked
    _topic_errors.pop(document.id, None)
    _topic_started.pop(document.id, None)
    _topic_account_blocked = None
    start_topic_backfill(document.id, user_id)


def start_topic_backfill(document_id: UUID, user_id: UUID) -> None:
    """Start topic detection for a document in the background, unless it is
    running already, was started less than TOPIC_RETRY_SECONDS ago, or the AI
    account is out of service."""
    import time
    from app.utils.background import spawn
    if document_id in _topic_running or _topic_account_blocked:
        return
    now = time.monotonic()
    if now - _topic_started.get(document_id, -TOPIC_RETRY_SECONDS) < TOPIC_RETRY_SECONDS:
        return
    _topic_started[document_id] = now
    spawn(backfill_document_topics_in_background(document_id, user_id))


async def backfill_document_topics_in_background(document_id: UUID, user_id: UUID) -> None:
    """Compute + cache Document.topics_json for one document. Awaited by
    process_document right after a document becomes ready, and started in
    the background (start_topic_backfill) by request handlers that must
    respond immediately (GET /documents/, PathService).

    Opens its own short-lived session rather than reusing the request's
    (the request has already returned by the time this runs). A failure is
    logged (the document then has no topics yet and is tried again later)."""
    import time
    from app.database import SessionLocal
    global _topic_account_blocked
    if document_id in _topic_running:
        return
    _topic_running.add(document_id)
    _topic_started[document_id] = time.monotonic()
    _topic_errors.pop(document_id, None)
    try:
        with SessionLocal() as s:
            doc = s.query(Document).filter(Document.id == document_id).first()
            if doc:
                await QuizService(s).ensure_document_topics(user_id, doc)
    except AIAccountError as exc:
        _topic_account_blocked = str(exc)
        _topic_errors[document_id] = str(exc)
        logger.error("Topic detection stopped until retried (AI account): %s - document %s", exc, document_id)
    except Exception:
        _topic_errors[document_id] = TOPIC_FAILED
        logger.exception("Topic detection failed for document %s", document_id)
    finally:
        _topic_running.discard(document_id)
