from typing import List, Optional

import asyncio

import httpx

from app.ai.errors import account_error
from app.config import settings

# Transient HTTP status codes worth retrying (rate limits / upstream blips).
_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 8
_BACKOFF_BASE_SECONDS = 2.0
_BACKOFF_CAP_SECONDS = 65.0
# While a person waits for an answer (a search query), give up much sooner.
_INTERACTIVE_ATTEMPTS = 3
_INTERACTIVE_CAP_SECONDS = 5.0


def _backoff_seconds(
    attempt: int, response: "httpx.Response | None" = None, cap: float = _BACKOFF_CAP_SECONDS,
) -> float:
    """Wait time before the next attempt.

    Honors a ``Retry-After`` header (OpenAI sends one on 429s); otherwise
    exponential backoff (2s, 4s, 8s, ...) capped at `cap`. ``attempt`` is 1-based.
    """
    if response is not None:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                return min(float(raw), cap)
            except ValueError:
                pass
    return min(_BACKOFF_BASE_SECONDS ** attempt, cap)


class EmbeddingProvider:
    """Generate text embeddings via the OpenAI embeddings API.

    Uses the same OPENAI_API_KEY as the chat and vision calls. The vector size
    is EMBEDDING_DIMENSION (the Qdrant collection is created with it), asked of
    the model through ``dimensions``.
    """

    API_URL = "https://api.openai.com/v1/embeddings"
    MAX_BATCH = 100  # texts per request; keeps one request well under the token cap

    def __init__(self):
        self.api_key = settings.openai_api_key
        self.model = settings.openai_embedding_model
        self.dimension = settings.embedding_dimension

    async def embed(self, texts: List[str], interactive: bool = False) -> List[List[float]]:
        """Embed a batch of texts (up to MAX_BATCH). Returns one vector each.

        `interactive`: someone is waiting for this (a search query) - at most
        _INTERACTIVE_ATTEMPTS tries, waits capped at _INTERACTIVE_CAP_SECONDS,
        instead of the minutes a background document run may wait out.
        An exhausted quota or a bad key fails at once (AIAccountError).
        """
        attempts = _INTERACTIVE_ATTEMPTS if interactive else _MAX_ATTEMPTS
        cap = _INTERACTIVE_CAP_SECONDS if interactive else _BACKOFF_CAP_SECONDS
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured")

        payload = {"model": self.model, "input": texts, "dimensions": self.dimension}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=60.0) as client:
            response: httpx.Response | None = None
            last_error: Exception | None = None
            for attempt in range(1, attempts + 1):
                try:
                    response = await client.post(self.API_URL, json=payload, headers=headers)
                except httpx.RequestError as exc:
                    # No response came back at all (timeout, connection reset,
                    # DNS blip...) - retry it exactly like a 5xx/429 response
                    # instead of failing the whole document on one network
                    # hiccup in the middle of a long pipeline.
                    last_error = exc
                    response = None
                    if attempt < attempts:
                        await asyncio.sleep(_backoff_seconds(attempt, cap=cap))
                    continue
                problem = account_error(response)
                if problem is not None:
                    raise problem
                if response.status_code not in _RETRYABLE_STATUS:
                    break
                last_error = httpx.HTTPStatusError(
                    f"{response.status_code} from {self.API_URL}",
                    request=response.request,
                    response=response,
                )
                # Transient failure (rate limit / blip) - wait and retry.
                if attempt < attempts:
                    await asyncio.sleep(_backoff_seconds(attempt, response, cap))
            if response is None:
                # Every attempt failed at the network level before any
                # response came back.
                raise RuntimeError(
                    f"OpenAI embeddings: không kết nối được sau {attempts} lần thử "
                    f"({type(last_error).__name__}: {last_error})"
                ) from last_error
            if response.status_code >= 400:
                # Only mention the retry budget when we actually exhausted it
                # (a transient failure that kept failing); a first-try 4xx
                # (bad key, malformed request) should not claim retries.
                suffix = f" (đã thử {attempts} lần)" if last_error is not None else ""
                detail = ""
                try:
                    detail = response.json().get("error", {}).get("message", "")
                except Exception:
                    pass
                raise httpx.HTTPStatusError(
                    f"OpenAI embeddings trả {response.status_code} {detail}{suffix}".strip(),
                    request=response.request,
                    response=response,
                )
            data = response.json()

        # One item per input, each carrying its input's position.
        items = sorted(data["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in items]

    async def embed_batched(self, texts: List[str]) -> List[List[float]]:
        """Embed many texts, splitting into batches of MAX_BATCH."""
        if not texts:
            return []
        results: List[List[float]] = []
        for i in range(0, len(texts), self.MAX_BATCH):
            results.extend(await self.embed(texts[i : i + self.MAX_BATCH]))
        return results
