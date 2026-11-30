"""OpenAI chat client: retries, account errors, no made-up answers, streaming. No real HTTP."""
import asyncio
import json

import httpx
import pytest

from app.ai import llm as llm_module
from app.ai.errors import AIAccountError, AIUnavailableError
from app.ai.llm import LLMManager, OpenAIProvider
from app.config import settings

# conftest swaps these for blockers in every test; keep the real ones here.
REAL_GENERATE = OpenAIProvider.generate
REAL_STREAM = OpenAIProvider.generate_stream


def answer(text: str) -> dict:
    return {"choices": [{"message": {"content": text}}]}


def sse(*pieces: str) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n" for p in pieces]
    return ("".join(lines) + "data: [DONE]\n\n").encode()


@pytest.fixture
def server(monkeypatch):
    """Replies from a list of (status, body); body is a dict (JSON), bytes (stream) or an exception."""
    state = {"requests": [], "replies": [], "slept": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        status, body = state["replies"].pop(0) if len(state["replies"]) > 1 else state["replies"][0]
        if isinstance(body, Exception):
            raise body
        if isinstance(body, bytes):
            return httpx.Response(status, content=body, headers={"Content-Type": "text/event-stream"})
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def no_sleep(seconds):
        state["slept"].append(seconds)

    monkeypatch.setattr(OpenAIProvider, "generate", REAL_GENERATE)
    monkeypatch.setattr(OpenAIProvider, "generate_stream", REAL_STREAM)
    monkeypatch.setattr(llm_module, "_http", lambda: client)
    monkeypatch.setattr(llm_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    return state


def collect(manager: LLMManager, prompt: str = "hỏi") -> str:
    async def run():
        return "".join([piece async for piece in manager.generate_stream(prompt)])
    return asyncio.run(run())


def test_answer_comes_back_with_system_prompt_and_history(server):
    server["replies"] = [(200, answer("Đáp án"))]

    text = asyncio.run(LLMManager().generate(
        "câu hỏi", system_prompt="hệ thống", history=[{"role": "user", "content": "trước"}],
    ))

    assert text == "Đáp án"
    body = json.loads(server["requests"][0].content)
    assert [m["role"] for m in body["messages"]] == ["system", "user", "user"]
    assert body["messages"][-1]["content"] == "câu hỏi"


def test_transient_errors_are_retried(server):
    server["replies"] = [(429, {"error": {"code": "rate_limit_exceeded"}}), (503, {}), (200, answer("Được"))]

    assert asyncio.run(LLMManager().generate("hỏi")) == "Được"
    assert len(server["requests"]) == 3
    assert len(server["slept"]) == 2


def test_connection_errors_are_retried(server):
    server["replies"] = [(0, httpx.ConnectError("mất mạng")), (200, answer("Được"))]

    assert asyncio.run(LLMManager().generate("hỏi")) == "Được"


def test_still_failing_raises_unavailable_never_a_placeholder(server):
    server["replies"] = [(500, {})]

    with pytest.raises(AIUnavailableError):
        asyncio.run(LLMManager().generate("hỏi"))
    assert len(server["requests"]) == 3


def test_out_of_quota_is_not_retried(server):
    server["replies"] = [(429, {"error": {"code": "insufficient_quota"}})]

    with pytest.raises(AIAccountError):
        asyncio.run(LLMManager().generate("hỏi"))
    assert len(server["requests"]) == 1


def test_missing_key_is_an_account_error(server, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")

    with pytest.raises(AIAccountError):
        asyncio.run(LLMManager().generate("hỏi"))
    assert server["requests"] == []


def test_empty_answer_is_unavailable(server):
    server["replies"] = [(200, answer("  "))]

    with pytest.raises(AIUnavailableError):
        asyncio.run(LLMManager().generate("hỏi"))


def test_images_go_at_low_detail(server):
    server["replies"] = [(200, answer("Thấy rồi"))]

    asyncio.run(LLMManager().generate("giải bài này", images=[(b"\x89PNG", "image/png")]))

    content = json.loads(server["requests"][0].content)["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "giải bài này"}
    assert content[1]["image_url"]["detail"] == "low"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_stream_yields_pieces_in_order(server):
    server["replies"] = [(200, sse("Xin ", "chào", "!"))]

    assert collect(LLMManager()) == "Xin chào!"
    assert json.loads(server["requests"][0].content)["stream"] is True


def test_stream_retries_before_any_text(server):
    server["replies"] = [(502, {}), (200, sse("Được"))]

    assert collect(LLMManager()) == "Được"
    assert len(server["requests"]) == 2


def test_stream_out_of_quota_raises(server):
    server["replies"] = [(429, {"error": {"code": "insufficient_quota"}})]

    with pytest.raises(AIAccountError):
        collect(LLMManager())


def test_stream_with_no_text_is_unavailable(server):
    server["replies"] = [(200, b"data: [DONE]\n\n")]

    with pytest.raises(AIUnavailableError):
        collect(LLMManager())


def test_helpers_keep_their_old_fallbacks_when_ai_fails(server):
    """Quiz / topic / grading helpers (regions 3-4) still get their "unusable
    answer" result instead of an exception."""
    server["replies"] = [(500, {})]
    manager = LLMManager()

    assert asyncio.run(manager.generate_quiz("Chủ đề", 3, "medium")) == []
    verdicts = asyncio.run(manager.verify_quiz_questions("Môn", None, [{"question_text": "?", "options": ["a", "b"]}]))
    assert verdicts == [{"ok": False, "reason": "Chưa kiểm được"}]  # fail-closed
    assert asyncio.run(manager.grade_essay("Đề", "{}", "Bài")) is None


def test_topic_detection_reports_ai_failure_instead_of_guessing(server):
    """Topic detection raises (the background task logs it and tries again
    later) rather than caching an empty topic list for a document."""
    server["replies"] = [(500, {})]

    with pytest.raises(AIUnavailableError):
        asyncio.run(LLMManager().list_topics("Môn", "nội dung"))


def test_lesson_summary_raises_instead_of_saving_a_fake_text(server):
    server["replies"] = [(500, {})]

    with pytest.raises(AIUnavailableError):
        asyncio.run(LLMManager().summarize_topic("Môn", "Chủ đề"))
