from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Tuple
from uuid import UUID
from app.ai.rag import RAGPipeline
from app.ai.llm import llm_manager, MATH_RULE
from app.ai.figures import figure_for_answer, inspect_top_figure
from app.config import settings


# System prompts

# Minimal chat prompt: the app is a thin passthrough between the user and the
# model. No persona / style instructions - the model answers in its default
# voice. MATH_RULE is kept because the frontend renders math only when the
# model wraps formulas in $...$ / $$...$$ (remark-math + katex).
SYSTEM_PROMPT_CHAT = """Bạn là AI Gia Sư học tập. Trả lời bằng tiếng Việt, tự nhiên, đúng trọng tâm.
Nếu không chắc, nói rõ là không chắc và gợi ý cách kiểm tra - không bịa.
""" + MATH_RULE

SYSTEM_PROMPT_RAG = """Bạn là AI Gia Sư, một trợ lý học tập tiếng Việt.
Khi nội dung tài liệu được cung cấp bên dưới:
- Chỉ dùng nó khi câu hỏi THỰC SỰ liên quan đến nội dung đó; trích dẫn nguồn (tên tài liệu) khi dùng.
- Nếu câu hỏi không liên quan đến tài liệu, hãy trả lời bằng kiến thức chung như một cuộc hỏi đáp bình thường - KHÔNG nhắc "không tìm thấy trong tài liệu" hay từ chối.
- Không bịa: không có gì trong tài liệu thì rõ ràng chia tách "theo tài liệu" với "kiến thức chung".
- Trả lời rõ ràng, đúng trọng tâm, bằng tiếng Việt.
""" + MATH_RULE

@dataclass
class PreparedAnswer:
    """Everything needed to ask the model for one answer - built first, so
    the same turn can be answered all at once (answer) or piece by piece
    (answer_stream)."""
    prompt: str
    system_prompt: str
    history: List[Dict[str, Any]]
    mode: str
    sources: Optional[List[Dict[str, Any]]] = None
    temperature: float = 0.7
    images: List[Tuple[bytes, str]] = field(default_factory=list)

    def result(self, content: str) -> Dict[str, Any]:
        return {"content": content, "mode": self.mode, "sources": self.sources}


def _history_turns(conversation_history: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """User/assistant turns that have content, in order, as OpenAI messages
    (the size is already bounded upstream - chat_service._get_history_for_context)."""
    return [
        {"role": m["role"], "content": m["content"]}
        for m in (conversation_history or [])
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]


def _previous_question(conversation_history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    for m in reversed(conversation_history or []):
        if m.get("role") == "user" and m.get("content"):
            return m["content"]
    return None


class AIOrchestrator:
    """Builds the model call for a chat turn: plain chat, or document-grounded
    (RAG) when documents are given."""

    def __init__(self):
        self.rag_pipeline = RAGPipeline()

    async def prepare(
        self,
        user_id: UUID,
        message: str,
        mode: str = "chat",
        conversation_history: Optional[List[Dict[str, Any]]] = None,
        document_ids: Optional[List[UUID]] = None,
        search_hint: Optional[str] = None,
        images: Optional[List[Tuple[bytes, str]]] = None,
        on_status: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> PreparedAnswer:
        """`search_hint` is extra text for the document search only (e.g. the
        transcript of an attached image); `images` go to the model with the
        question (see llm._user_content)."""
        history = _history_turns(conversation_history)
        if mode == "rag":
            prepared = await self._prepare_rag(
                user_id, message, history, conversation_history, document_ids, search_hint, on_status,
            )
            if prepared is not None:
                prepared.images = list(images or []) + prepared.images
                return prepared
        # Plain chat (or nothing relevant found in the documents): a thin
        # passthrough - history as a proper multi-turn messages array.
        return PreparedAnswer(
            prompt=message, system_prompt=SYSTEM_PROMPT_CHAT, history=history,
            mode="chat", images=list(images or []),
        )

    async def _prepare_rag(
        self,
        user_id: UUID,
        message: str,
        history: List[Dict[str, Any]],
        conversation_history: Optional[List[Dict[str, Any]]],
        document_ids: Optional[List[UUID]],
        search_hint: Optional[str],
        on_status: Optional[Callable[[str], Awaitable[None]]],
    ) -> Optional[PreparedAnswer]:
        """Retrieval is a SUGGESTION, not a gate: None when nothing relevant
        was found, and the caller answers as a normal chat question (no
        document context, no sources) instead of refusing."""
        query = f"{message}\n{search_hint}" if search_hint else message
        search_results = await self.rag_pipeline.search_followup(
            query=query,
            user_id=user_id,
            previous=_previous_question(conversation_history),
            document_ids=document_ids,
            limit=8,
            score_threshold=settings.rag_score_threshold,
        )
        if not search_results:
            return None
        context = self.rag_pipeline.build_context(message, search_results)
        sources = self.rag_pipeline.extract_sources(search_results)

        # Query-time vision: when a top hit carries a figure, let the vision
        # model look at the ACTUAL image and fold its analysis into the
        # context (see figures.inspect_top_figure for the limits).
        figure_note, figure_images, figure_line = None, [], None
        if settings.rag_figure_in_answer:
            # G 2.3: the answer call looks at the figure itself (no extra call)
            found = await figure_for_answer(user_id, search_results, on_status=on_status)
            if found is not None:
                figure_images, figure_line = [found[0]], found[1]
        else:
            figure_note = await inspect_top_figure(user_id, message, search_results, on_status=on_status)

        # The document context (and figure analysis) are the "material" for
        # this turn, so they live in the CURRENT user message; history stays a
        # separate multi-turn array so the model follows the conversation.
        prompt_parts = [f"Câu hỏi: {message}", f"\n{context}"]
        if figure_note:
            prompt_parts.append(f"\nPHÂN TÍCH HÌNH (do mô hình thị giác nhìn ảnh gốc): {figure_note}")
        if figure_line:
            prompt_parts.append(f"\n{figure_line}")
        # temperature 0.3 keeps RAG answers tighter and more document-grounded
        # than plain chat's default 0.7.
        return PreparedAnswer(
            prompt="\n\n".join(prompt_parts), system_prompt=SYSTEM_PROMPT_RAG,
            history=history, mode="rag", sources=sources, temperature=0.3, images=figure_images,
        )

    async def answer(self, prepared: PreparedAnswer) -> str:
        return await llm_manager.generate(
            prompt=prepared.prompt, system_prompt=prepared.system_prompt, history=prepared.history,
            images=prepared.images or None, temperature=prepared.temperature,
            separate_system=True,
        )

    async def answer_stream(self, prepared: PreparedAnswer) -> AsyncIterator[str]:
        async for piece in llm_manager.generate_stream(
            prompt=prepared.prompt, system_prompt=prepared.system_prompt, history=prepared.history,
            images=prepared.images or None, temperature=prepared.temperature,
            separate_system=True,
        ):
            yield piece

    async def process_request(self, user_id: UUID, message: str, **kwargs) -> Dict[str, Any]:
        """prepare + the whole answer at once: {"content", "mode", "sources"}."""
        prepared = await self.prepare(user_id, message, **kwargs)
        return prepared.result(await self.answer(prepared))


# Singleton instance
ai_orchestrator = AIOrchestrator()
