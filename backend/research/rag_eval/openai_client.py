"""The two OpenAI calls the evaluation needs: embeddings and a JSON answer.

Embeddings are cached on disk (rag_eval/cache/, ignored by git), so running
the evaluation again costs nothing. Every call's tokens are counted; call
cost_report() at the end to see what the run cost.
"""
import hashlib
import json
import time

import httpx
import numpy as np

from common.env import RESEARCH_DIR, openai_key

CACHE = RESEARCH_DIR / "rag_eval" / "cache"
EMBED_MODEL = "text-embedding-3-small"
FULL_DIM = 1536
# USD per 1M tokens (input, output), OpenAI price list 12/2026.
PRICES = {"text-embedding-3-small": (0.02, 0.0), "gpt-4o-mini": (0.15, 0.60)}
USAGE: dict[str, list[int]] = {}


def _post(path: str, payload: dict) -> dict:
    for attempt in range(6):
        try:
            response = httpx.post(
                f"https://api.openai.com/v1/{path}", json=payload, timeout=120,
                headers={"Authorization": f"Bearer {openai_key()}"},
            )
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if response.status_code in (429, 500, 502, 503, 504):
            time.sleep(min(2 ** attempt, 30))
            continue
        if response.status_code != 200:
            raise SystemExit(f"OpenAI trả lỗi {response.status_code}: {response.text[:300]}")
        data = response.json()
        usage = data.get("usage") or {}
        used = USAGE.setdefault(payload["model"], [0, 0])
        used[0] += usage.get("prompt_tokens", 0)
        used[1] += usage.get("completion_tokens", 0)
        return data
    raise SystemExit("OpenAI không trả lời sau nhiều lần thử. Thử lại sau ít phút.")


def _cache_file(text: str):
    digest = hashlib.sha1(f"{EMBED_MODEL}\n{text}".encode("utf-8")).hexdigest()
    return CACHE / digest[:2] / f"{digest}.npy"


def embed(texts: list[str]) -> np.ndarray:
    """One 1536-number vector per text (rows), from the cache when possible."""
    out = np.zeros((len(texts), FULL_DIM), dtype=np.float32)
    missing = []
    for i, text in enumerate(texts):
        path = _cache_file(text)
        if path.is_file():
            out[i] = np.load(path)
        else:
            missing.append(i)
    for start in range(0, len(missing), 100):
        batch = missing[start:start + 100]
        data = _post("embeddings", {"model": EMBED_MODEL, "input": [texts[i] for i in batch]})
        for i, item in zip(batch, sorted(data["data"], key=lambda d: d["index"])):
            vector = np.array(item["embedding"], dtype=np.float32)
            out[i] = vector
            path = _cache_file(texts[i])
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, vector)
        print(f"  embedding: {min(start + 100, len(missing))}/{len(missing)} đoạn mới")
    return out


def shorten(matrix: np.ndarray, dim: int) -> np.ndarray:
    """The first `dim` numbers of each vector, scaled back to length 1 -
    the same as asking OpenAI for `dimensions=dim` (the app uses 768)."""
    part = matrix[:, :dim].astype(np.float64)
    norms = np.linalg.norm(part, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return part / norms


def chat_json(prompt: str, model: str = "gpt-4o-mini", temperature: float = 0.3) -> dict:
    data = _post("chat/completions", {
        "model": model, "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    })
    try:
        return json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, json.JSONDecodeError):
        return {}


def cost_report() -> str:
    total = 0.0
    parts = []
    for model, (tokens_in, tokens_out) in USAGE.items():
        price_in, price_out = PRICES.get(model, (0.0, 0.0))
        cost = tokens_in * price_in / 1e6 + tokens_out * price_out / 1e6
        total += cost
        parts.append(f"{model}: {tokens_in + tokens_out} token")
    return f"Chi phí lần chạy này: {total:.4f} USD ({'; '.join(parts) or 'không gọi API'})"
