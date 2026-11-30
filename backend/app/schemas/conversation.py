from pydantic import BaseModel, Field
from typing import Optional, List
from uuid import UUID
from datetime import datetime
from app.config import settings
from app.models.message import MessageRole


class ConversationBase(BaseModel):
    subject_id: Optional[UUID] = None
    title: Optional[str] = None


class ConversationCreate(ConversationBase):
    pass


class ConversationUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)


class ConversationResponse(ConversationBase):
    id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    last_message: Optional[str] = None
    message_count: int = 0
    # Set for the Q&A of one Lộ trình topic ("Học" screen), None otherwise.
    topic: Optional[str] = None

    class Config:
        from_attributes = True


class ConversationListResponse(BaseModel):
    total: int
    conversations: List[ConversationResponse]


class MessageBase(BaseModel):
    content: str = Field(..., min_length=1)


class MessageCreate(MessageBase):
    pass


class MessageResponse(MessageBase):
    id: UUID
    conversation_id: UUID
    role: MessageRole
    message_metadata: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MessageListResponse(BaseModel):
    total: int
    messages: List[MessageResponse]


class ChatRequest(BaseModel):
    conversation_id: Optional[UUID] = None
    # Every earlier message is re-sent with each later question, so one
    # question is capped (settings.chat_message_max_chars, ~2.5 A4 pages).
    content: str = Field(..., min_length=1, max_length=settings.chat_message_max_chars)
    mode: str = Field(default="chat")  # chat, rag
    document_ids: Optional[List[UUID]] = None
    subject_id: Optional[UUID] = None
    # Uploaded first via POST /conversations/attachments; recorded on the
    # user message so the conversation shows them on every device.
    attachment_ids: Optional[List[UUID]] = None
    # Name of a NEW conversation (the app makes it from the first question);
    # without one the server uses the start of the question.
    title: Optional[str] = Field(default=None, max_length=255)
    # "Gửi lại" after a failed answer: answer this already-saved question
    # (the conversation's latest message) instead of saving it again.
    retry_message_id: Optional[UUID] = None


class ChatAttachmentResponse(BaseModel):
    id: UUID
    name: str
    type: str
    size: int
    # PDFs only: the document made from it (same id) is processed in the
    # background - poll GET /documents/{id}/status until "ready".
    document_status: Optional[str] = None


class ChatResponse(BaseModel):
    message: MessageResponse
    sources: Optional[List[dict]] = None
    new_conversation: bool = False
