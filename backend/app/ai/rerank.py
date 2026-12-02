"""Rerank (B6, 02/12/2026): gpt-4o-mini puts the candidate chunks of a search
in order of how well they help answer the question. Off by default
(RAG_RERANK): turned on only if research/rag_eval measures it better (owner's
choice). The same prompt is in research/rag_eval/rerank.py - keep them equal."""
import json
import logging
import re

from app.ai.llm import llm_manager
from app.config import settings

log = logging.getLogger(__name__)
SNIPPET = 600


def rerank_prompt(question: str, texts: list[str]) -> str:
    parts = "\n".join(f"[{i}] {' '.join(text.split())[:SNIPPET]}" for i, text in enumerate(texts))
    return (
        "Xếp các đoạn tài liệu dưới đây theo mức giúp trả lời câu hỏi, đoạn giúp nhiều nhất trước. "
        "Chỉ dựa vào nội dung các đoạn. Trả JSON {\"order\": [số của các đoạn]} gồm mọi đoạn.\n"
        f"Câu hỏi: {question}\nCác đoạn:\n{parts}"
    )


def parse_order(answer: str, n: int) -> list[int]:
    """The indices in the model's order, then any it left out (original order)."""
    try:
        data = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
        raw = data.get("order", [])
    except (ValueError, AttributeError):
        raw = [int(x) for x in re.findall(r"\d+", answer)]
    seen, order = set(), []
    for item in raw:
        if isinstance(item, (int, str)) and str(item).isdigit() and int(item) < n and int(item) not in seen:
            seen.add(int(item))
            order.append(int(item))
    return order + [i for i in range(n) if i not in seen]


async def rerank(question: str, chunks: list[dict], limit: int) -> list[dict]:
    """The `limit` most helpful chunks; the given order if the model fails."""
    if len(chunks) <= 1:
        return chunks[:limit]
    try:
        answer = await llm_manager.generate(
            rerank_prompt(question, [chunk.get("content", "") for chunk in chunks]),
            temperature=0.0, max_tokens=200, model=settings.openai_model,
        )
        return [chunks[i] for i in parse_order(answer, len(chunks))][:limit]
    except Exception:  # noqa: BLE001 - a search must still answer
        log.warning("Rerank failed; keeping the search order", exc_info=True)
        return chunks[:limit]
