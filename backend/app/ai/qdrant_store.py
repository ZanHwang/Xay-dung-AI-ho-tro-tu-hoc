import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional, TypeVar
from uuid import UUID, uuid4

from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import ApiException, UnexpectedResponse

from app.ai.embedding import EmbeddingProvider
from app.config import settings

# Retry budget for talking to Qdrant Cloud - a network blip (timeout,
# connection reset...) during upsert used to fail the whole document
# immediately with no retry at all.
_UPSERT_MAX_ATTEMPTS = 5
_UPSERT_BACKOFF_BASE_SECONDS = 2.0
_UPSERT_BACKOFF_CAP_SECONDS = 30.0
# Points per upsert request. One point is ~16 KB of JSON (768 floats + text);
# Qdrant refuses a request over 32 MB, i.e. ~2000 chunks (a ~400-page book).
UPSERT_BATCH = 200

T = TypeVar("T")


def _missing_collection(exc: Exception) -> bool:
    """Qdrant answered 404: the collection does not exist (yet)."""
    return isinstance(exc, UnexpectedResponse) and exc.status_code == 404


class QdrantStore:
    """Stores and retrieves document chunks in Qdrant Cloud."""

    def __init__(self) -> None:
        self.client = AsyncQdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key or None,
            # Without an explicit timeout this client has none (can hang
            # indefinitely on a dropped connection) - would leave a document
            # stuck at "embedding" even with a perfectly healthy server
            # process (no restart involved). The retry loop around upsert()
            # below bounds total attempts; this bounds each individual one.
            timeout=30,
        )
        self.collection = settings.qdrant_collection_name
        self.embedding = EmbeddingProvider()

    async def ensure_collection(self) -> None:
        """Create the collection (and its payload indexes) if missing.

        Runs once at startup (main.py) and again only when Qdrant answers that
        the collection is missing (_with_collection) - not before every
        search: that cost three extra round trips (~0.9 s) per question.

        Qdrant requires a payload index on any key used in a filter, so we
        index ``user_id`` and ``document_id`` here. This is idempotent and
        runs for both new and pre-existing collections.
        """
        exists = await self.client.collection_exists(self.collection)
        if not exists:
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=settings.embedding_dimension,
                    distance=models.Distance.COSINE,
                ),
            )

        for key in ("user_id", "document_id"):
            try:
                await self.client.create_payload_index(
                    collection_name=self.collection,
                    field_name=key,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            except Exception:
                # Index already exists (or the field is empty on a brand-new
                # collection) - safe to ignore.
                pass

    async def _with_collection(self, call: Callable[[], Awaitable[T]]) -> T:
        """Run `call`; if the collection is missing, create it and run it once more."""
        try:
            return await call()
        except ApiException as exc:
            if not _missing_collection(exc):
                raise
        await self.ensure_collection()
        return await call()

    async def _retrying(self, call: Callable[[], Awaitable[T]], what: str) -> T:
        """Run `call` with the retry budget for network blips (and a missing
        collection created on the way)."""
        for attempt in range(1, _UPSERT_MAX_ATTEMPTS + 1):
            try:
                return await self._with_collection(call)
            except ApiException as exc:
                # Network blip or bad response talking to Qdrant Cloud -
                # retry with backoff instead of failing the whole document
                # on one transient failure.
                if attempt == _UPSERT_MAX_ATTEMPTS:
                    raise RuntimeError(
                        f"Qdrant: {what} sau {_UPSERT_MAX_ATTEMPTS} lần thử "
                        f"({type(exc).__name__}: {exc})"
                    ) from exc
                await asyncio.sleep(min(_UPSERT_BACKOFF_BASE_SECONDS ** attempt, _UPSERT_BACKOFF_CAP_SECONDS))
        raise AssertionError("unreachable")

    async def store_chunks(
        self,
        document_id: UUID,
        user_id: UUID,
        document_name: str,
        chunks: List[str],
        figures: Optional[List[str]] = None,
    ) -> int:
        """Embed and upsert all chunks for a document. Returns chunk count.

        ``figures`` is an optional parallel list: a relative path (served by
        the figures endpoint) when a chunk is a figure caption, else None.
        The UI uses it to show the actual image next to the source line.
        """
        if not chunks:
            return 0

        # G 1.6: with EMBED_TITLE the document's name is embedded in front of
        # each chunk (the stored text stays the chunk itself).
        inputs = [f"{document_name}\n{chunk}" for chunk in chunks] if settings.embed_title else chunks
        vectors = await self.embedding.embed_batched(inputs)
        points = [
            models.PointStruct(
                id=str(uuid4()),
                vector=vector,
                payload={
                    "document_id": str(document_id),
                    "user_id": str(user_id),
                    "document_name": document_name,
                    "chunk_index": index,
                    "content": text,
                    "figure": (figures[index] if figures and index < len(figures) else None),
                },
            )
            for index, (text, vector) in enumerate(zip(chunks, vectors))
        ]

        # In batches (UPSERT_BATCH), each with its own retries.
        for start in range(0, len(points), UPSERT_BATCH):
            batch = points[start:start + UPSERT_BATCH]
            await self._retrying(
                lambda batch=batch: self.client.upsert(collection_name=self.collection, points=batch),
                "không lưu được vector",
            )
        return len(points)

    async def search(
        self,
        query: str,
        user_id: UUID,
        document_ids: Optional[List[UUID]] = None,
        limit: int = 5,
        score_threshold: Optional[float] = None,
        vector: Optional[List[float]] = None,
    ) -> List[Dict[str, Any]]:
        """Find the most relevant chunks for a query within a user's docs.
        `vector`: the query's embedding when the caller already has it.

        `score_threshold` (cosine similarity, same scale as the `score` this
        returns) drops anything below it - use it when the caller wants
        "however many are actually relevant" rather than a fixed top-N.
        """
        # A person is waiting: few, short retries (see EmbeddingProvider.embed).
        if vector is None:
            vector = (await self.embedding.embed([query], interactive=True))[0]
        conditions = [
            models.FieldCondition(
                key="user_id", match=models.MatchValue(value=str(user_id))
            ),
        ]
        if document_ids:
            conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=[str(doc_id) for doc_id in document_ids]),
                )
            )

        response = await self._with_collection(lambda: self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=models.Filter(must=conditions),
            limit=limit,
            score_threshold=score_threshold,
            with_payload=True,
        ))

        results = []
        for point in response.points:
            payload = point.payload or {}
            results.append(
                {
                    "id": str(point.id),
                    "document_id": payload.get("document_id"),
                    "document_name": payload.get("document_name"),
                    "page": payload.get("chunk_index"),
                    "content": payload.get("content", ""),
                    # Relative path of the stored figure (None for text chunks).
                    "figure": payload.get("figure"),
                    "score": float(point.score or 0.0),
                }
            )
        return results

    async def document_chunks(self, user_id: UUID, document_id: UUID) -> List[Dict[str, Any]]:
        """Every stored chunk of one document, in document order
        (chunk_index) - for reading a whole document (topic detection, quizzes
        that cover all of it) rather than the few chunks nearest a query."""
        conditions = models.Filter(must=[
            models.FieldCondition(key="user_id", match=models.MatchValue(value=str(user_id))),
            models.FieldCondition(key="document_id", match=models.MatchValue(value=str(document_id))),
        ])
        chunks: List[Dict[str, Any]] = []
        offset = None
        while True:
            points, offset = await self._with_collection(lambda offset=offset: self.client.scroll(
                collection_name=self.collection,
                scroll_filter=conditions,
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            ))
            for point in points:
                payload = point.payload or {}
                chunks.append({
                    "id": str(point.id),
                    "document_id": payload.get("document_id"),
                    "document_name": payload.get("document_name"),
                    "chunk_index": payload.get("chunk_index") or 0,
                    "content": payload.get("content", ""),
                })
            if offset is None:
                break
        chunks.sort(key=lambda chunk: chunk["chunk_index"])
        return chunks

    async def keyword_chunks(self, user_id: UUID, document_ids: Optional[List[UUID]] = None) -> List[Dict[str, Any]]:
        """Every text chunk of a user's documents (or of the given ones), for
        the keyword (BM25) half of the hybrid search."""
        conditions = [models.FieldCondition(key="user_id", match=models.MatchValue(value=str(user_id)))]
        if document_ids:
            conditions.append(models.FieldCondition(
                key="document_id", match=models.MatchAny(any=[str(doc_id) for doc_id in document_ids]),
            ))
        chunks: List[Dict[str, Any]] = []
        offset = None
        while True:
            points, offset = await self._with_collection(lambda offset=offset: self.client.scroll(
                collection_name=self.collection, scroll_filter=models.Filter(must=conditions),
                limit=256, offset=offset, with_payload=True, with_vectors=False,
            ))
            for point in points:
                payload = point.payload or {}
                if payload.get("content"):
                    chunks.append({
                        "id": str(point.id),
                        "document_id": payload.get("document_id"),
                        "document_name": payload.get("document_name"),
                        "page": payload.get("chunk_index"),
                        "content": payload.get("content", ""),
                        "figure": payload.get("figure"),
                    })
            if offset is None:
                break
        return chunks

    async def delete_document(self, document_id: UUID, user_id: UUID) -> None:
        """Remove all chunks belonging to a document - called on document
        delete, and before re-embedding (process_document) so a re-run never
        leaves duplicate chunks from an earlier attempt alongside the new
        ones. A document with nothing stored yet is a harmless no-op.

        Same retry budget as store_chunks() - a transient network blip here
        must not fail the whole (re-)processing attempt before it even gets
        to upsert the new chunks.
        """
        await self._retrying(
            lambda: self.client.delete(
                collection_name=self.collection,
                points_selector=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=str(document_id)),
                        ),
                        models.FieldCondition(
                            key="user_id",
                            match=models.MatchValue(value=str(user_id)),
                        ),
                    ]
                ),
            ),
            "không xóa được dữ liệu cũ",
        )

qdrant_store = QdrantStore()
