from fastapi import APIRouter, Depends, File, HTTPException, status, Query, Response, UploadFile
from sqlalchemy.orm import Session
from typing import Optional
from uuid import UUID
from app.ai.orchestrator import ai_orchestrator
from app.database import get_db, get_session_factory
from app.schemas.conversation import (
    ConversationCreate, ConversationUpdate, ConversationResponse,
    ConversationListResponse, MessageResponse, MessageListResponse,
    ChatRequest, ChatResponse, ChatAttachmentResponse
)
from app.services.conversation_service import ConversationService
from app.services.chat_service import ChatService
from app.services.chat_attachment_service import ChatAttachmentService
from app.services.document_service import DocumentService
from app.utils.background import spawn
from app.utils.security import get_current_user
from app.utils.sse import stream_events
from app.models import User

router = APIRouter()


def get_conversation_service(db: Session = Depends(get_db)) -> ConversationService:
    return ConversationService(db)


def get_chat_service(db: Session = Depends(get_db)) -> ChatService:
    return ChatService(db)


def get_attachment_service(db: Session = Depends(get_db)) -> ChatAttachmentService:
    return ChatAttachmentService(db)


@router.get("/", response_model=ConversationListResponse)
def get_conversations(
    subject_id: Optional[UUID] = Query(None, description="Filter by subject"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: Optional[str] = Query(None, max_length=120, description="Only titles containing this"),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service)
):
    """
    Get all conversations for the current user.
    """
    conversations, total = service.get_conversations_by_user(
        current_user.id, subject_id, limit, offset, search=q
    )

    conversation_responses = service.get_conversations_with_last_message(conversations)

    return ConversationListResponse(total=total, conversations=conversation_responses)


@router.post("/", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    data: ConversationCreate,
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service)
):
    """
    Create a new conversation.
    """
    conversation = service.create_conversation(current_user.id, data)
    return service.get_conversation_with_last_message(conversation)


@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service)
):
    """
    Get a specific conversation.
    """
    conversation = service.get_conversation_by_id(conversation_id, current_user.id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy cuộc trò chuyện."
        )
    return service.get_conversation_with_last_message(conversation)


@router.put("/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    conversation_id: UUID,
    data: ConversationUpdate,
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service)
):
    """
    Update conversation title.
    """
    conversation = service.update_conversation(conversation_id, current_user.id, data)
    return service.get_conversation_with_last_message(conversation)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    attachments: ChatAttachmentService = Depends(get_attachment_service),
):
    """
    Delete a conversation, all its messages and its attachment files.
    """
    if service.get_conversation_by_id(conversation_id, current_user.id):
        await attachments.purge_conversation(conversation_id, current_user.id)
    service.delete_conversation(conversation_id, current_user.id)
    return None


@router.post("/attachments", response_model=ChatAttachmentResponse, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    attachments: ChatAttachmentService = Depends(get_attachment_service),
):
    """Store an image/PDF for an upcoming chat message (shared storage, so the
    conversation shows it on every device). Send its id in ChatRequest.attachment_ids."""
    attachment = await attachments.upload(current_user.id, file)
    document_status = None
    if attachment.media_type == "application/pdf":
        # Read it right away (same pipeline as subject documents), while the
        # user is still typing; the app waits for "ready" before sending.
        spawn(DocumentService(None).process_document(attachment.id, current_user.id))
        document_status = "uploaded"
    return ChatAttachmentResponse(
        id=attachment.id, name=attachment.name, type=attachment.media_type, size=attachment.size,
        document_status=document_status,
    )


@router.get("/attachments/{attachment_id}")
async def download_attachment(
    attachment_id: UUID,
    current_user: User = Depends(get_current_user),
    attachments: ChatAttachmentService = Depends(get_attachment_service),
):
    attachment, data = await attachments.content(attachment_id, current_user.id)
    return Response(content=data, media_type=attachment.media_type, headers={
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    })


@router.delete("/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(
    attachment_id: UUID,
    current_user: User = Depends(get_current_user),
    attachments: ChatAttachmentService = Depends(get_attachment_service),
):
    await attachments.delete(attachment_id, current_user.id)
    return None


@router.get("/{conversation_id}/messages", response_model=MessageListResponse)
def get_messages(
    conversation_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service)
):
    """
    Get messages for a conversation.
    """
    messages, total = service.get_messages(
        conversation_id, current_user.id, limit, offset
    )
    return MessageListResponse(total=total, messages=messages)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service)
):
    """
    Send a message and get AI response.
    """
    conversation, user_msg, ai_msg, sources, new_conversation = await service.process_chat(
        current_user.id, request
    )

    return ChatResponse(
        message=MessageResponse.model_validate(ai_msg),
        sources=sources,
        new_conversation=new_conversation
    )


@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    session_factory=Depends(get_session_factory),
):
    """Send a message; the answer comes back piece by piece (server-sent
    events): `start` {conversation_id, user_message_id, new_conversation,
    title} once the question is saved, `status` {text} while images /
    figures are read, `delta` {text} for each piece of the answer, then
    `done` {message, sources, grounded} after the answer is saved - or
    `error` {message} (nothing saved for the answer; send again with
    retry_message_id)."""
    user_id = current_user.id

    async def work(emit) -> None:
        # Its own DB session: the request's one is closed before a streamed
        # body runs.
        db = session_factory()
        try:
            service = ChatService(db)
            turn = await service.open_turn(user_id, request)
            await emit("start", {
                "conversation_id": turn.conversation.id,
                "user_message_id": turn.user_message.id,
                "new_conversation": turn.new_conversation,
                "title": turn.conversation.title,
            })

            async def on_status(text: str) -> None:
                await emit("status", {"text": text})

            prepared = await service.prepare_turn(turn, user_id, request, on_status=on_status)
            pieces = []
            async for piece in ai_orchestrator.answer_stream(prepared):
                pieces.append(piece)
                await emit("delta", {"text": piece})
            message = await service.finish_turn(turn, user_id, "".join(pieces))
            await emit("done", {
                "message": MessageResponse.model_validate(message).model_dump(mode="json"),
                "sources": prepared.sources or [],
                "grounded": prepared.mode == "rag",
            })
        finally:
            db.close()

    return stream_events(work)
