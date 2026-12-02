"""Rerank variant of the search comparison: gpt-4o-mini reorders the first
candidates. Same prompt as the app (app/ai/rerank.py) - keep them equal."""
import re

from rag_eval.openai_client import chat_json

SNIPPET = 600


def rerank_prompt(question: str, texts: list[str]) -> str:
    parts = "\n".join(f"[{i}] {' '.join(text.split())[:SNIPPET]}" for i, text in enumerate(texts))
    return (
        "Xếp các đoạn tài liệu dưới đây theo mức giúp trả lời câu hỏi, đoạn giúp nhiều nhất trước. "
        "Chỉ dựa vào nội dung các đoạn. Trả JSON {\"order\": [số của các đoạn]} gồm mọi đoạn.\n"
        f"Câu hỏi: {question}\nCác đoạn:\n{parts}"
    )


def rerank_ids(question: str, ids: list[int], chunks: list[str]) -> list[int]:
    """ids (chunk indices, best first) reordered by the model; unchanged on failure."""
    if len(ids) <= 1:
        return ids
    try:
        raw = chat_json(rerank_prompt(question, [chunks[i] for i in ids]), temperature=0.0).get("order", [])
    except Exception:  # noqa: BLE001 - keep the measurement going
        return ids
    seen, order = set(), []
    for item in raw:
        if re.fullmatch(r"\d+", str(item)) and int(item) < len(ids) and int(item) not in seen:
            seen.add(int(item))
            order.append(int(item))
    order += [i for i in range(len(ids)) if i not in seen]
    return [ids[i] for i in order]
