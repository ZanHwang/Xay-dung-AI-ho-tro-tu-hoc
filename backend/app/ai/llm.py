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
# Plan S4 (06/12/2026): the display rules the renderer needs - Vietnamese
# words inside a formula in \text{} (else they lose their spaces), chemistry
# in \ce{}, units in \text{}, and "$" kept for formulas only (a price written
# "$5" next to a formula breaks both). The frontend repairs these too
# (frontend/features/tutor/services/math-text.ts); this avoids them at the source.
MATH_RULE = (
    "- Quy tắc trình bày (không nói gì về chủ đề câu hỏi): ký hiệu hay biểu thức "
    "toán học nào xuất hiện trong câu trả lời thì bọc trong $...$ (trong dòng) hoặc "
    "$$...$$ (riêng dòng), ví dụ $x^2$, $\\frac{a}{b}$ — không viết trần như x^2 hay a/b. "
    "Chữ tiếng Việt trong công thức đặt trong \\text{...}, ví dụ $v = \\frac{\\text{quãng đường}}{t}$; "
    "đơn vị viết $9{,}8\\ \\text{m/s}^2$; công thức và phương trình hóa học dùng \\ce{...}, ví dụ "
    "$\\ce{2H2 + O2 -> 2H2O}$. Dấu $ chỉ dùng cho công thức: tiền tệ viết USD hoặc đồng."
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


# Reasoning models (gpt-5 and later, o-series) take max_completion_tokens - which
# also covers their hidden reasoning, hence the headroom - and no temperature.
REASONING_HEADROOM = 4000


def is_reasoning_model(model: str) -> bool:
    return (model or "").lower().startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))


def model_params(model: str, max_tokens: int, temperature: float) -> Dict[str, Any]:
    """The output cap / temperature fields a chat completion of `model` takes (G 6.1)."""
    if is_reasoning_model(model):
        return {
            "max_completion_tokens": max_tokens + REASONING_HEADROOM,
            "reasoning_effort": settings.reasoning_effort,
        }
    return {"temperature": temperature, "max_tokens": max_tokens}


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
        model = kwargs.get("model") or self.model
        payload = {
            "model": model,
            # messages: full multi-turn list when LLMManager passes one
            # (proper OpenAI roles); else a single user message.
            "messages": kwargs.get("messages") or [{"role": "user", "content": prompt}],
            # 4000 tokens (~3000 words): enough for fuller, multi-step
            # explanations. gpt-4o-mini allows up to 16k output tokens.
            **model_params(model, kwargs.get("max_tokens", 4000), kwargs.get("temperature", 0.7)),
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
    for item in images:
        # (bytes, mime) at low detail; a third item sets the detail (G 2.3:
        # a document figure sent with the answer is read at "auto").
        data, mime = item[0], item[1]
        detail = item[2] if len(item) > 2 else "low"
        parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}", "detail": detail},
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
Mỗi câu hỏi có 4 đáp án, chỉ 1 đáp án đúng. Phần giải thích nêu nội dung đáp án đúng, không gọi theo chữ cái A/B/C/D.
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

    async def verify_quiz_questions(
        self,
        subject: str,
        topic: Optional[str],
        questions: List[Dict[str, Any]],
        context: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """AI critic for a whole set at once (one call, the material sent
        once): for each question, does it belong to the subject/topic and is
        the marked answer right? Returns [{"ok": bool, "reason": str}] in the
        same order. A question missing from the reply, or an unusable reply,
        counts as NOT verified (fail-closed)."""
        if not questions:
            return []
        listing = "\n\n".join(
            f"Câu {i}: {q.get('question_text')}\n"
            + "\n".join(f"  {chr(65 + j)}. {opt}" for j, opt in enumerate(q.get("options") or []))
            + f"\n  Đáp án được đánh dấu đúng: {chr(65 + int(q.get('correct_answer') or 0))}"
            for i, q in enumerate(questions, 1)
        )
        if topic:
            scope_rule = (
                f'(1) câu hỏi kiểm tra ĐÚNG chủ đề "{topic}" (môn {subject}) — câu chỉ thuộc môn hoặc thuộc chủ đề '
                f"khác của môn (dù gần) thì KHÔNG đạt;"
            )
        else:
            scope_rule = f'(1) câu hỏi thuộc môn "{subject}";'
        prompt = f"""Bạn là giám khảo câu hỏi trắc nghiệm, chấm khắt khe. Với TỪNG câu dưới đây, kiểm tra độc lập:
{scope_rule}
(2) đáp án được đánh dấu là đúng, là đáp án DUY NHẤT đúng, và (khi có nội dung tham khảo) có căn cứ trong nội dung đó;
(3) câu hỏi rõ ràng, không mơ hồ. Chỉ cần sai một điều kiện là KHÔNG đạt.
{f"Nội dung tham khảo:{chr(10)}{context}{chr(10)}" if context else ""}
{listing}

Trả lời JSON: {{"results": [{{"index": 1, "ok": true|false, "reason": "lý do ngắn"}}, ...]}} — đủ {len(questions)} câu, đúng thứ tự.
Chỉ trả lời JSON."""
        response = await self._generate_or_empty(
            prompt, temperature=0.0, max_tokens=150 + 60 * len(questions), model=settings.quality_model,
        )
        parsed = self._parse_json_object(response) or {}
        by_index: Dict[int, Dict[str, Any]] = {}
        for item in parsed.get("results") or []:
            if isinstance(item, dict) and isinstance(item.get("index"), int):
                by_index[item["index"]] = item
        out = []
        for i in range(1, len(questions) + 1):
            item = by_index.get(i) or {}
            ok = item.get("ok") is True
            reason = str(item.get("reason") or "").strip() or ("Đúng phạm vi" if ok else "Chưa kiểm được")
            out.append({"ok": ok, "reason": reason})
        return out

    async def list_topics(self, subject: str, text: str, part: int = 1, parts: int = 1) -> List[str]:
        """The knowledge topics that one part of a document actually covers,
        in the order they appear. No fixed number: each topic is one study
        session and one quiz's worth of material."""
        where = f" (phần {part}/{parts} của tài liệu)" if parts > 1 else ""
        prompt = f"""Đây là nội dung một tài liệu của môn "{subject}"{where}.
Liệt kê các CHỦ ĐỀ KIẾN THỨC mà nội dung này thực sự trình bày, theo thứ tự xuất hiện.
- Mỗi chủ đề là một phần kiến thức đủ cho một buổi học và một bài quiz khoảng 10-20 câu:
  không quá vụn (một định nghĩa lẻ), không quá rộng (cả tài liệu). Thước đo cỡ (không phải số
  bắt buộc): một chủ đề thường ứng với khoảng 2-4 trang nội dung; mỗi nhóm kiến thức có nội dung
  riêng (ví dụ từng nhóm chất, từng kỹ thuật, từng loại) là một chủ đề riêng.
- Chỉ liệt kê chủ đề có nội dung thật trong tài liệu; KHÔNG thêm cho đủ số, KHÔNG gộp cho bớt số.
- Bỏ phần không phải kiến thức (mục lục, lời nói đầu, thông tin hành chính).
- Tên chủ đề ngắn gọn, đúng thuật ngữ trong tài liệu.

{text}

Trả lời JSON: {{"topics": ["chủ đề 1", "chủ đề 2", ...]}}. Chỉ trả lời JSON."""
        response = await self.generate(prompt, temperature=0.2, max_tokens=2000)
        return self._topic_list(response)

    async def merge_topics(self, subject: str, parts: List[List[str]], pages: Optional[int] = None) -> List[str]:
        """The final topic list of a document, from the per-part lists (one
        list for a short document): duplicates and near-duplicates become one
        topic, umbrella titles and crumbs are folded into real study units,
        and the list is put in learn-this-before-that order. No fixed count:
        `pages` only gives the model a yardstick for how big a topic is."""
        size_hint = (
            f"\n- Tài liệu dài khoảng {pages} trang. Thước đo cỡ (không phải số bắt buộc): một chủ đề thường "
            f"ứng với khoảng 2-4 trang nội dung."
            if pages else ""
        )
        listing = "\n\n".join(
            (f"Phần {i}:\n" if len(parts) > 1 else "") + "\n".join(f"- {t}" for t in topics)
            for i, topics in enumerate(parts, 1) if topics
        )
        prompt = f"""Môn "{subject}". Đây là các chủ đề tìm được khi đọc một tài liệu{" theo từng phần, theo thứ tự trang" if len(parts) > 1 else ""}:

{listing}

Biên tập thành danh sách CHỦ ĐỀ HỌC cuối cùng cho Lộ trình của tài liệu này:
- Gộp các chủ đề trùng hoặc gần trùng ý (cùng nội dung, khác cách gọi; hoặc một cái là phần nhỏ của cái kia) thành MỘT, đặt tên thống nhất.
- Bỏ chủ đề "bao trùm" (tên chung của cả tài liệu, phần giới thiệu tổng quan); nội dung thật của nó đã nằm trong các chủ đề khác.
- Chủ đề quá vụn (một ví dụ, một định nghĩa lẻ) thì gộp vào chủ đề chứa nó.
- Mỗi chủ đề cuối cùng phải đủ cho một buổi học và một bài quiz 10-20 câu. Không thêm chủ đề mới; không bỏ phần kiến thức nào.
- Mỗi nhóm kiến thức có nội dung riêng (ví dụ từng nhóm chất, từng kỹ thuật, từng loại) giữ là một chủ đề riêng — KHÔNG dồn nhiều nhóm như vậy vào một chủ đề.{size_hint}
- Số chủ đề là bao nhiêu thì bấy nhiêu, theo đúng nội dung — không cố cho đủ, không cố cho ít.
- Sắp theo thứ tự nên học trước - sau (kiến thức nền trước; thường gần thứ tự trong tài liệu).

Trả lời JSON: {{"topics": ["chủ đề theo thứ tự", ...]}}. Chỉ trả lời JSON."""
        response = await self.generate(prompt, temperature=0.2, max_tokens=3000, model=settings.quality_model)
        merged = self._topic_list(response)
        if merged:
            return merged
        # Unusable reply: keep every part's topics in page order, exact duplicates removed.
        seen, flat = set(), []
        for topics in parts:
            for t in topics:
                if t.lower() not in seen:
                    seen.add(t.lower())
                    flat.append(t)
        return flat

    def _topic_list(self, response: str) -> List[str]:
        parsed = self._parse_json_object(response) or {}
        result: List[str] = []
        seen = set()
        for t in parsed.get("topics") or []:
            if isinstance(t, str) and t.strip() and t.strip().lower() not in seen:
                seen.add(t.strip().lower())
                result.append(t.strip()[:200])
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


# Singleton instance
llm_manager = LLMManager()
