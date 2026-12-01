import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai.errors import AIUnavailableError
from app.ai.figures import shrink_image
from app.ai.history import trim_history
from app.ai.orchestrator import PreparedAnswer, ai_orchestrator
from app.ai.vision import transcribe_chat_image
from app.config import settings
from app.models import Conversation, DocumentStatus, Message, MessageRole
from app.schemas.conversation import ChatRequest, ConversationCreate
from app.services.chat_attachment_service import ChatAttachmentService
from app.services.conversation_service import ConversationService
from app.services.storage import chat_attachment_key, storage

StatusCallback = Callable[[str], Awaitable[None]]

IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
# High detail reads the image at up to 2048 px anyway; the copy that goes
# along with the answer is low detail (a fixed ~2,800 tokens on gpt-4o-mini).
TRANSCRIBE_SIDE = 2048
ANSWER_IMAGE_SIDE = 1024
TITLE_CHARS = 60
IMAGE_UNREADABLE = "Không đọc được ảnh đính kèm. Bạn thử gửi lại, hoặc chụp ảnh rõ hơn."


def title_from_question(question: str) -> str:
    """A conversation name from its first question: the first line, at most
    TITLE_CHARS characters, cut at a word."""
    lines = (question or "").strip().splitlines()
    line = re.sub(r"\s+", " ", lines[0]).strip() if lines else ""
    if len(line) <= TITLE_CHARS:
        return line or "Cuộc trò chuyện mới"
    cut = line[:TITLE_CHARS].rsplit(" ", 1)[0] or line[:TITLE_CHARS]
    return cut.rstrip(" ,.;:") + "…"


def _attachments(message: Message) -> List[Dict[str, Any]]:
    try:
        meta = json.loads(message.message_metadata) if message.message_metadata else {}
    except (ValueError, TypeError):
        meta = {}
    return list((meta or {}).get("attachments") or [])


def _attachment_notes(attachments: List[Dict[str, Any]]) -> str:
    """What the model is told about a message's attachments: each image's
    transcript (read once, see _read_images), each PDF's name."""
    notes = []
    for item in attachments:
        if item.get("type") in IMAGE_TYPES and item.get("transcript"):
            notes.append(f"[Ảnh đính kèm \"{item.get('name')}\":\n{item['transcript']}]")
        elif item.get("type") == "application/pdf":
            notes.append(f"[Tệp PDF đính kèm: {item.get('name')}]")
    return "\n\n".join(notes)


@dataclass
class ChatTurn:
    """One question being answered: the conversation, the saved question,
    and (after prepare_turn) the model call."""
    conversation: Conversation
    user_message: Message
    new_conversation: bool
    prepared: Optional[PreparedAnswer] = None


class ChatService:
    def __init__(self, db: Session):
        self.db = db
        self.conversation_service = ConversationService(db)
        self.attachments = ChatAttachmentService(db)

    # ------------------------------------------------------------------
    # One turn: open (save the question) -> prepare -> answer -> finish
    # ------------------------------------------------------------------

    async def open_turn(self, user_id: UUID, request: ChatRequest) -> ChatTurn:
        """The conversation (created when new, named from the app's title or
        the question) and the saved question - or, for "Gửi lại", the
        question already saved by an attempt whose answer failed."""
        conversation = None
        if request.conversation_id:
            conversation = self.conversation_service.get_conversation_by_id(request.conversation_id, user_id)
        if request.retry_message_id:
            if conversation is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy cuộc trò chuyện.")
            return ChatTurn(conversation, self._retry_message(conversation, request.retry_message_id), False)

        new_conversation = conversation is None
        if new_conversation:
            title = (request.title or "").strip() or title_from_question(request.content)
            conversation = self.conversation_service.create_conversation(
                user_id, ConversationCreate(subject_id=request.subject_id, title=title[:255]),
            )

        # Save the question (with its attachments, so they show on every device)
        user_meta = None
        if request.attachment_ids:
            attached = self.attachments.attach_to_conversation(request.attachment_ids, user_id, conversation.id)
            if attached:
                user_meta = json.dumps({"attachments": attached}, ensure_ascii=False)
        user_message = await self.conversation_service.create_message_async(
            conversation.id, user_id, MessageRole.USER, request.content, metadata=user_meta,
        )
        return ChatTurn(conversation, user_message, new_conversation)

    def _retry_message(self, conversation: Conversation, message_id: UUID) -> Message:
        """The question to answer again: this conversation's newest question,
        with no answer saved at or after it."""
        question = (
            self.db.query(Message)
            .filter(Message.conversation_id == conversation.id, Message.role == MessageRole.USER)
            .order_by(Message.created_at.desc())
            .first()
        )
        answered = question is not None and self.db.query(Message).filter(
            Message.conversation_id == conversation.id,
            Message.role == MessageRole.ASSISTANT,
            Message.created_at >= question.created_at,
        ).first() is not None
        if question is None or question.id != message_id or answered:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Câu hỏi này đã có câu trả lời hoặc không còn là câu cuối của cuộc trò chuyện.",
            )
        return question

    async def prepare_turn(
        self, turn: ChatTurn, user_id: UUID, request: ChatRequest, on_status: Optional[StatusCallback] = None,
    ) -> PreparedAnswer:
        attachments = _attachments(turn.user_message)
        # Reading an image may call the AI: hand the DB connection back first.
        self._release_connection()
        images = await self._read_images(user_id, turn.user_message, attachments, on_status)
        notes = _attachment_notes(attachments)

        # Documents to search: the ones the app sends (a subject's documents,
        # a "Học" lesson's document) plus every PDF attached anywhere in this
        # conversation that is ready.
        document_ids = list(request.document_ids or [])
        for document in self.attachments.conversation_documents(turn.conversation.id, user_id):
            if document.status == DocumentStatus.READY and document.id not in document_ids:
                document_ids.append(document.id)
        mode = "rag" if document_ids else request.mode

        history = self._get_history_for_context(turn.conversation.id, turn.user_message.id)

        # A Lộ trình "Học" conversation carries its topic as context for the
        # AI only - the stored user message stays exactly what the user typed.
        question = turn.user_message.content
        if turn.conversation.topic:
            question = f"[Đang học chủ đề: {turn.conversation.topic}] {question}"
        if notes:
            question = f"{question}\n\n{notes}"

        transcripts = "\n".join(item["transcript"] for item in attachments if item.get("transcript"))
        # Every read is done; the search and the answer can take a minute.
        self._release_connection()
        turn.prepared = await ai_orchestrator.prepare(
            user_id,
            question,
            mode=mode,
            conversation_history=history,
            document_ids=document_ids or None,
            search_hint=transcripts[:2000] or None,
            images=images,
            on_status=on_status,
        )
        return turn.prepared

    def _release_connection(self) -> None:
        """Hand this session's DB connection back to the pool before a long
        AI call. Held idle that long, Neon's pooler can drop it and the answer
        saved afterwards would fail; the next query checks out a connection
        that pool_pre_ping has verified. Nothing is pending here (every write
        so far was committed), so the rollback only ends the read
        transaction; loaded objects reload on their next use."""
        self.db.rollback()

    async def _read_images(
        self,
        user_id: UUID,
        message: Message,
        attachments: List[Dict[str, Any]],
        on_status: Optional[StatusCallback],
    ) -> List[Tuple[bytes, str]]:
        """The question's images, shrunk, to go along with the answer (low
        detail). Each image is written out as text ONCE (high detail) and the
        text saved on the message, so later turns and "Gửi lại" never pay for
        reading it again."""
        wanted = [item for item in attachments if item.get("type") in IMAGE_TYPES]
        if not wanted:
            return []
        raw = await asyncio.gather(*(storage.try_get(chat_attachment_key(user_id, item["id"])) for item in wanted))
        missing = [item for item, data in zip(wanted, raw) if data is not None and not item.get("transcript")]
        if missing:
            if on_status is not None:
                await on_status("Đang đọc ảnh…")

            async def transcribe(item: Dict[str, Any], data: bytes) -> None:
                image, mime = await run_in_threadpool(shrink_image, data, TRANSCRIBE_SIDE, item.get("type"))
                text = await transcribe_chat_image(image, mime)
                if not text or not text.strip():
                    raise AIUnavailableError(IMAGE_UNREADABLE)
                item["transcript"] = text.strip()

            by_id = {item["id"]: data for item, data in zip(wanted, raw)}
            await asyncio.gather(*(transcribe(item, by_id[item["id"]]) for item in missing))
            await run_in_threadpool(self._save_attachments, message, attachments)
        images = []
        for item, data in zip(wanted, raw):
            if data is not None:
                images.append(await run_in_threadpool(shrink_image, data, ANSWER_IMAGE_SIDE, item.get("type")))
        return images

    def _save_attachments(self, message: Message, attachments: List[Dict[str, Any]]) -> None:
        try:
            meta = json.loads(message.message_metadata) if message.message_metadata else {}
        except (ValueError, TypeError):
            meta = {}
        meta = {**(meta or {}), "attachments": attachments}
        message.message_metadata = json.dumps(meta, ensure_ascii=False)
        self.db.commit()

    async def finish_turn(self, turn: ChatTurn, user_id: UUID, content: str) -> Message:
        """Save the answer - only once it is complete (a failed answer saves
        nothing, and the question can be sent again with retry_message_id)."""
        prepared = turn.prepared
        meta = {"sources": prepared.sources or [], "mode": prepared.mode}
        return await self.conversation_service.create_message_async(
            turn.conversation.id, user_id, MessageRole.ASSISTANT, content, metadata=json.dumps(meta),
        )

    async def process_chat(
        self, user_id: UUID, request: ChatRequest
    ) -> Tuple[Conversation, Message, Message, List[dict], bool]:
        """The whole answer at once (the "Học" screen and the plain /chat)."""
        turn = await self.open_turn(user_id, request)
        prepared = await self.prepare_turn(turn, user_id, request)
        content = await ai_orchestrator.answer(prepared)
        ai_message = await self.finish_turn(turn, user_id, content)
        return turn.conversation, turn.user_message, ai_message, prepared.sources or [], turn.new_conversation

    def _get_history_for_context(
        self, conversation_id: UUID, exclude_message_id: UUID
    ) -> List[dict]:
        """The conversation so far, for the AI: messages BEFORE the current
        question, newest kept first within settings.ask_memory_messages and
        settings.ask_memory_chars (see app/ai/history.py). A message with
        attachments carries their text (image transcripts, PDF names). Each
        entry also carries the parsed message metadata."""
        limit = max(1, settings.ask_memory_messages)
        recent = self.conversation_service.get_recent_messages(conversation_id, limit + 1)
        # The current question is the newest row; it is sent separately.
        context_messages = [m for m in recent if m.id != exclude_message_id][-limit:]
        result = []
        for msg in context_messages:
            content = msg.content
            entry: Dict[str, Any] = {"role": msg.role.value, "content": content}
            if msg.message_metadata:
                try:
                    entry["metadata"] = json.loads(msg.message_metadata)
                except (ValueError, TypeError):
                    entry["metadata"] = {}
            if msg.role == MessageRole.USER:
                notes = _attachment_notes(_attachments(msg))
                if notes:
                    entry["content"] = f"{content}\n\n{notes}"
            result.append(entry)
        return trim_history(result, limit, settings.ask_memory_chars, settings.ask_memory_message_chars)

    def get_conversation_history(
        self, conversation_id: UUID, user_id: UUID, limit: int = 50, offset: int = 0
    ) -> Tuple[List[Message], int]:
        """Get conversation history."""
        return self.conversation_service.get_messages(
            conversation_id, user_id, limit, offset
        )
