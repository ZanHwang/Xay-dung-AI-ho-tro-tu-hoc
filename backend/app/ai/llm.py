from typing import Optional, Dict, Any, List, AsyncIterator, Tuple
import asyncio
import base64
import json
import logging

import httpx

from app.ai.errors import AIAccountError, AIUnavailableError, MISSING_KEY_MESSAGE, account_error
from app.config import settings

logger = logging.getLogger(__name__)

# Note on math: the frontend renders math via remark-math + katex, but ONLY
# when the model wraps formulas in $...$ (inline) or $$...$$ (display). A bare
# "x^2" is shown literally. So every math-capable prompt carries MATH_RULE.
# Defined here (not orchestrator.py, which imports llm_manager FROM this
# module) so orchestrator.py/reading_service.py can import it without a cycle.
# Worded as a pure display rule: an earlier "Khi viết công thức / biểu thức
# toán..." made the model read "công thức tiếng Anh" (English grammar
# structures) as maths formulas in English (measured: 4/4 times).
MATH_RULE = (
    "- Quy tắc trình bày (không nói gì về chủ đề câu hỏi): ký hiệu hay biểu thức "
    "toán học nào xuất hiện trong câu trả lời thì bọc trong $...$ (trong dòng) hoặc "
    "$$...$$ (riêng dòng), ví dụ $x^2$, $\\frac{a}{b}$ — không viết trần như x^2 hay a/b."
)


OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
# Transient failures worth another try (not 401 / insufficient_quota - see
# errors.account_error, those raise AIAccountError at once).
_RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
_ATTEMPTS = 3
_BACKOFF_CAP_SECONDS = 10.0
# Connecting should be quick; a long answer (4000 tokens) can take ~1 min to
# write, so reading gets room to finish instead of being cut at 60 s.
_TIMEOUT = httpx.Timeout(120.0, connect=10.0)

_client: Optional[httpx.AsyncClient] = None


def _http() -> httpx.AsyncClient:
    """One shared connection pool for every chat call (no new TLS handshake
    per call). Closed on shutdown by close_http_client (main.py)."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=_TIMEOUT)
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def _wait_seconds(attempt: int, response: Optional[httpx.Response]) -> float:
    """Retry-After when OpenAI sends one, else 2s, 4s; capped."""
    if response is not None:
        try:
            return min(float(response.headers.get("Retry-After", "")), _BACKOFF_CAP_SECONDS)
        except ValueError:
            pass
    return min(2.0 ** attempt, _BACKOFF_CAP_SECONDS)


class OpenAIProvider:
    """OpenAI chat completions. Never returns a made-up answer: a call that
    cannot be served raises AIAccountError (no quota, bad/missing key) or
    AIUnavailableError (still failing after retries)."""

    def __init__(self):
        self.model = settings.openai_model

    def _headers(self) -> Dict[str, str]:
        if not settings.openai_api_key:
            raise AIAccountError(MISSING_KEY_MESSAGE)
        return {"Authorization": f"Bearer {settings.openai_api_key}", "Content-Type": "application/json"}

    def _payload(self, prompt: str, kwargs: Dict[str, Any], stream: bool) -> Dict[str, Any]:
        payload = {
            "model": self.model,
            # messages: full multi-turn list when LLMManager passes one
            # (proper OpenAI roles); else a single user message.
            "messages": kwargs.get("messages") or [{"role": "user", "content": prompt}],
            "temperature": kwargs.get("temperature", 0.7),
            # 4000 tokens (~3000 words): enough for fuller, multi-step
            # explanations. gpt-4o-mini allows up to 16k output tokens.
            "max_tokens": kwargs.get("max_tokens", 4000),
        }
        if stream:
            payload["stream"] = True
        return payload

    async def generate(self, prompt: str, **kwargs) -> str:
        headers = self._headers()
        payload = self._payload(prompt, kwargs, stream=False)
        response: Optional[httpx.Response] = None
        for attempt in range(1, _ATTEMPTS + 1):
            response = None
            try:
                response = await _http().post(OPENAI_CHAT_URL, headers=headers, json=payload)
            except httpx.RequestError as exc:  # timeout / connection reset: retried
                logger.warning("OpenAI call failed (attempt %d): %s", attempt, exc)
            if response is not None:
                problem = account_error(response)
                if problem is not None:
                    raise problem
                if response.status_code < 400:
                    break
                logger.warning("OpenAI answered %d (attempt %d)", response.status_code, attempt)
                if response.status_code not in _RETRYABLE_STATUS:
                    raise AIUnavailableError()
            if attempt < _ATTEMPTS:
                await asyncio.sleep(_wait_seconds(attempt, response))
        if response is None or response.status_code >= 400:
            raise AIUnavailableError()
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError, TypeError):
            raise AIUnavailableError()
        if not content or not content.strip():
            raise AIUnavailableError()
        return content

    async def generate_stream(self, prompt: str, **kwargs) -> AsyncIterator[str]:
        """Yield the answer piece by piece as OpenAI writes it. Retried like
        generate() only while nothing has been yielded yet - once text has
        reached the caller, a failure raises AIUnavailableError instead of
        starting the answer over."""
        headers = self._headers()
        payload = self._payload(prompt, kwargs, stream=True)
        started = False
        for attempt in range(1, _ATTEMPTS + 1):
            failed: Optional[httpx.Response] = None
            try:
                async with _http().stream("POST", OPENAI_CHAT_URL, headers=headers, json=payload) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        problem = account_error(response)
                        if problem is not None:
                            raise problem
                        logger.warning("OpenAI answered %d (attempt %d)", response.status_code, attempt)
                        if response.status_code not in _RETRYABLE_STATUS:
                            raise AIUnavailableError()
                        failed = response
                    else:
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                piece = json.loads(data)["choices"][0]["delta"].get("content")
                            except (KeyError, IndexError, ValueError, TypeError, AttributeError):
                                continue
                            if piece:
                                started = True
                                yield piece
                        if not started:
                            raise AIUnavailableError()
                        return
            except httpx.RequestError as exc:
                logger.warning("OpenAI stream failed (attempt %d): %s", attempt, exc)
                if started:
                    raise AIUnavailableError()
            if attempt < _ATTEMPTS:
                await asyncio.sleep(_wait_seconds(attempt, failed))
        raise AIUnavailableError()


def _user_content(prompt: str, images: Optional[List[Tuple[bytes, str]]]) -> Any:
    """The user turn: plain text, or text + images at LOW detail (~85 base
    tokens each; the answer gets the images' full transcript as text, the
    picture only for layout - see chat_service image handling)."""
    if not images:
        return prompt
    parts: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    for data, mime in images:
        parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}", "detail": "low"},
        })
    return parts


class LLMManager:
    """Manager for LLM providers."""

    def __init__(self):
        self._provider: Optional[OpenAIProvider] = None

    @property
    def provider(self) -> OpenAIProvider:
        if self._provider is None:
            self._provider = OpenAIProvider()
        return self._provider

    @staticmethod
    def _build(
        prompt: str,
        system_prompt: Optional[str],
        history: Optional[List[Dict[str, Any]]],
        images: Optional[List[Tuple[bytes, str]]],
        kwargs: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        """Builds a proper OpenAI `messages` array: [system?, ...history, user].
        Without history or images (and without `separate_system=True`), keeps
        the legacy single user message built from `system_prompt + prompt` so
        those callers (quiz, topics, grading) behave as before. Answers to
        people always pass separate_system: pasted in front of the question,
        the instructions read as part of it."""
        separate = kwargs.pop("separate_system", False)
        if history or images or (separate and system_prompt):
            messages: List[Dict[str, Any]] = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.extend(history or [])
            messages.append({"role": "user", "content": _user_content(prompt, images)})
            return prompt, {**kwargs, "messages": messages}
        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return full_prompt, kwargs

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Tuple[bytes, str]]] = None,
        **kwargs
    ) -> str:
        """The whole answer at once. Raises AIAccountError / AIUnavailableError
        instead of ever returning a placeholder."""
        text, call_kwargs = self._build(prompt, system_prompt, history, images, kwargs)
        return await self.provider.generate(text, **call_kwargs)

    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Tuple[bytes, str]]] = None,
        **kwargs
    ) -> AsyncIterator[str]:
        """Like generate(), piece by piece (see OpenAIProvider.generate_stream)."""
        text, call_kwargs = self._build(prompt, system_prompt, history, images, kwargs)
        async for piece in self.provider.generate_stream(text, **call_kwargs):
            yield piece

    async def _generate_or_empty(self, prompt: str, **kwargs) -> str:
        """For the quiz / topic / grading helpers below: an AI failure gives
        "" so each keeps its existing "unusable answer" fallback (they are
        reviewed separately - region 3/4)."""
        try:
            return await self.generate(prompt, **kwargs)
        except (AIAccountError, AIUnavailableError) as exc:
            logger.warning("AI call failed, helper falls back: %s", exc)
            return ""

    async def generate_quiz(
        self,
        topic: str,
        num_questions: int,
        difficulty: str,
        context: Optional[str] = None,
        subject: Optional[str] = None,
        excluded: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Generate quiz questions using LLM.

        `excluded` (question texts already seen by the user) is passed so the
        model produces NEW questions instead of repeating the same ones.
        """
        scope = subject or topic
        prompt = f"""Tạo {num_questions} câu hỏi trắc nghiệm mới về phạm vi: {topic} (môn: {scope})
Độ khó: {difficulty}
Mỗi câu hỏi có 4 đáp án, chỉ 1 đáp án đúng.
Câu hỏi phải khác nhau về nội dung; tuyệt đối không lặp lại các câu dưới đây (nếu có):
{chr(10).join('- ' + e for e in (excluded or [])) if excluded else '(chưa có câu trước)'}
Trả lời theo format JSON như sau:
[
  {{
    "question_text": "Câu hỏi...",
    "options": ["Đáp án A", "Đáp án B", "Đáp án C", "Đáp án D"],
    "correct_answer": 0,
    "explanation": "Giải thích..."
  }}
]"""

        if context:
            prompt = f"Dựa trên nội dung sau:\n{context}\n\n{prompt}"

        response = await self._generate_or_empty(prompt)

        # Try to parse JSON from response
        try:
            # Extract JSON from response
            json_start = response.find("[")
            json_end = response.rfind("]") + 1
            if json_start != -1 and json_end != 0:
                return json.loads(response[json_start:json_end])
        except json.JSONDecodeError:
            pass

        return []

    def _parse_json_array(self, response: str) -> List[Dict[str, Any]]:
        """Extract and parse the first JSON array in a free-form LLM response."""
        if not response:
            return []
        try:
            start = response.find("[")
            end = response.rfind("]") + 1
            if start != -1 and end > start:
                parsed = json.loads(response[start:end])
                if isinstance(parsed, list):
                    return [q for q in parsed if isinstance(q, dict)]
        except json.JSONDecodeError:
            pass
        return []

    def _parse_json_object(self, response: str) -> Optional[Dict[str, Any]]:
        """Extract and parse the first JSON object in a free-form LLM response."""
        if not response:
            return None
        try:
            start = response.find("{")
            end = response.rfind("}") + 1
            if start != -1 and end > start:
                parsed = json.loads(response[start:end])
                if isinstance(parsed, dict):
                    return parsed
        except json.JSONDecodeError:
            pass
        return None

    async def verify_quiz_question(
        self,
        subject: str,
        topic: Optional[str],
        question: Dict[str, Any],
        context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """AI critic: does this generated question actually belong to the
        subject/topic, and is the marked answer correct?

        Returns {"ok": bool, "reason": str}. A missing/unknown `ok` is
        treated as NOT verified (fail-closed) so only confirmed questions
        reach the shared bank.
        """
        scope = topic or subject
        prompt = f"""Bạn là giám khảo câu hỏi. Kiểm tra câu hỏi sau thuộc đúng phạm vi "{scope}" (môn: {subject}) và đáp án được đánh dấu là ĐÚNG.
{f"Nội dung tham khảo:\n{context}\n" if context else ""}
Câu hỏi: {question.get('question_text')}
Đáp án: {question.get('options')}
Đáp án đúng (index): {question.get('correct_answer')}

Trả lời JSON ngắn gọn: {{"ok": true|false, "reason": "lý do"}}
Chỉ trả lời JSON, không kèm văn bản khác."""
        response = await self._generate_or_empty(prompt)
        verdict = self._parse_json_object(response) or {}
        ok = bool(verdict.get("ok"))
        reason = str(verdict.get("reason") or "").strip()
        if not reason:
            reason = "Đáp án chưa rõ ràng" if not ok else "Đúng phạm vi"
        return {"ok": ok, "reason": reason}

    async def suggest_topics(
        self,
        subject: str,
        context: Optional[str] = None,
        limit: int = 8,
        existing_topics: Optional[List[str]] = None,
    ) -> List[str]:
        """Ask the LLM for the main topics covered in the provided document
        context. Returns a list of topic names (may be empty).

        `existing_topics`, when given, asks the model to skip anything that
        means the same as one of them - even phrased differently (e.g.
        "Entropy" vs "Entropy thông tin") - which a plain string-equality
        dedupe downstream can't catch.
        """
        existing_block = ""
        if existing_topics:
            bullet_list = "\n".join(f"- {t}" for t in existing_topics)
            existing_block = (
                f"\n\nCác chủ đề đã có sẵn cho môn này (KHÔNG liệt kê lại, kể cả khi diễn đạt khác đi "
                f"nhưng cùng một ý):\n{bullet_list}\n"
            )
        prompt = f"""Từ nội dung tài liệu của môn "{subject}" dưới đây, liệt kê tối đa {limit} chủ đề kiến thức chính MỚI được đề cập (rút gọn, đúng lĩnh vực, không trùng nhau).{existing_block}
{context or "(không có nội dung)"}

Trả lời JSON: {{"topics": ["chủ đề 1", "chủ đề 2", ...]}}
Chỉ trả lời JSON. Nếu không có chủ đề nào thực sự mới, trả {{"topics": []}}."""
        response = await self._generate_or_empty(prompt)
        parsed = self._parse_json_object(response) or {}
        topics = parsed.get("topics") or []
        result: List[str] = []
        for t in topics:
            if isinstance(t, str) and t.strip():
                result.append(t.strip())
            if len(result) >= limit:
                break
        return result

    async def order_topics(
        self,
        subject: str,
        ordered: List[str],
        new_topics: List[str],
    ) -> List[str]:
        """Merge `new_topics` into `ordered`, asking the LLM to place every
        topic in a sensible learn-this-before-that sequence (used by Lộ
        trình's real topic gating - see PathService.topic_progress).

        Strictly validated: the result is only trusted if it contains EXACTLY
        the same set of topics as `ordered | new_topics` (no dropped/added/
        reworded entries). Any mismatch, or an unusable response, falls back
        to the old behavior of just appending `new_topics` at the end - never
        loses a topic.
        """
        fallback = ordered + [t for t in new_topics if t not in ordered]
        if not new_topics:
            return ordered
        expected = set(ordered) | set(new_topics)

        existing_block = (
            "\n".join(f"{i+1}. {t}" for i, t in enumerate(ordered))
            if ordered else "(chưa có chủ đề nào)"
        )
        new_block = "\n".join(f"- {t}" for t in new_topics)
        prompt = f"""Môn học: "{subject}".
Danh sách chủ đề đã có, ĐANG theo đúng thứ tự nên học trước-sau:
{existing_block}

Các chủ đề MỚI cần chèn thêm vào danh sách trên (giữ nguyên chữ, không viết lại):
{new_block}

Hãy trả về TOÀN BỘ danh sách (cả chủ đề cũ và mới), sắp xếp lại theo đúng thứ tự
nên học trước - sau hợp lý nhất cho môn này (kiến thức nền trước, nâng cao sau).
Giữ nguyên văn từng chủ đề (không đổi chữ, không bỏ sót, không thêm chủ đề khác).

Trả lời JSON: {{"topics": ["chủ đề theo đúng thứ tự", ...]}}
Chỉ trả lời JSON."""
        response = await self._generate_or_empty(prompt)
        parsed = self._parse_json_object(response) or {}
        topics = parsed.get("topics")
        if not isinstance(topics, list):
            return fallback
        result = [t.strip() for t in topics if isinstance(t, str) and t.strip()]
        if set(result) != expected or len(result) != len(expected):
            return fallback
        return result

    async def summarize_topic(self, subject: str, topic: str, context: Optional[str] = None) -> str:
        """Write a short, beginner-friendly explanation of `topic` for the
        subject's Lộ trình "Học" screen, grounded in `context` (RAG excerpts)
        when available. Plain prose, not JSON - returned as-is."""
        if context:
            prompt = f"""Viết một bài tóm tắt/giải thích ngắn gọn, dễ hiểu về chủ đề "{topic}"
trong môn "{subject}", dựa trên nội dung tài liệu dưới đây. Khi dùng thông tin cụ
thể từ tài liệu, trích nguồn ngay trong câu văn (tên tài liệu, trang nếu có).
Viết bằng tiếng Việt, khoảng 150-250 từ, văn phong gần gũi như đang giảng cho
người mới học.

{context}"""
        else:
            prompt = f"""Viết một bài tóm tắt/giải thích ngắn gọn, dễ hiểu về chủ đề "{topic}"
trong môn "{subject}" bằng kiến thức chung (chưa có tài liệu nào của người học về
chủ đề này). Viết bằng tiếng Việt, khoảng 150-250 từ, văn phong gần gũi như đang
giảng cho người mới học. Mở đầu bằng 1 câu lưu ý ngắn là nội dung này chưa được
đối chiếu với tài liệu cụ thể của người học."""
        response = await self.generate(prompt + "\n\n" + MATH_RULE)
        return response.strip()

    async def grade_essay(self, prompt: str, rubric_json: str, essay: str) -> Optional[Dict[str, Any]]:
        """Ask the LLM to score an essay strictly against a barem (rubric).

        Returns the raw parsed {"scores": [...], "total", "max_total",
        "overall"} object, or None when the response is unusable (the caller
        then falls back to 60% of each criterion)."""
        user_prompt = (
            f"ĐỀ: {prompt}\n"
            f"BAREM: {rubric_json}\n"
            f"BÀI LÀM:\n{essay}"
        )
        response = await self._generate_or_empty(
            user_prompt,
            system_prompt=(
                "Bạn là giáo viên chấm tự luận. Chỉ trả JSON, không giải thích: "
                "{scores:[{criterion, score, max, quote, feedback}], total, max_total, overall}. "
                "Trích quote đúng câu trong bài làm. Chấm chặt theo barem."
            ),
            temperature=0.1,
            max_tokens=1500,
        )
        return self._parse_json_object(response) if response else None


# Singleton instance
llm_manager = LLMManager()
