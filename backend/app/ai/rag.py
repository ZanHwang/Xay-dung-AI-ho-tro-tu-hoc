from typing import List, Optional, Dict, Any
from uuid import UUID
import asyncio
import re
import logging

from app.ai.hybrid import KeywordIndex, rrf_merge
from app.ai.qdrant_store import qdrant_store
from app.ai.rerank import rerank
from app.config import settings

log = logging.getLogger(__name__)
# A chunk found only by keywords joins the answer when it is among this many
# strongest keyword matches (an exact rare term), never a weak keyword match.
KEYWORD_ONLY_TOP = 3


class RAGPipeline:
    """
    RAG (Retrieval-Augmented Generation) pipeline for document-based Q&A.
    Retrieval is done against the shared Qdrant store that is populated
    during document upload.
    """

    # PDF pages are tagged into the extracted text as "[Trang N]"; chunks
    # overlap, so the LAST marker inside a chunk is the page its ending
    # (the most-cited) content came from.
    _PAGE_MARKER = re.compile(r"\[Trang (\d+)\]")

    @classmethod
    def _page_of(cls, result: Dict[str, Any]) -> Optional[str]:
        """Best-effort real page number for a chunk.

        Qdrant only stores a chunk_index; the true page lives inside the
        text as a "[Trang N]" marker. Prefer that, fall back to the index.
        """
        content = result.get("content") or ""
        markers = cls._PAGE_MARKER.findall(content)
        if markers:
            return str(markers[-1])
        # Non-PDF documents have no page markers; don't fake a page.
        return None

    async def search_documents(
        self,
        query: str,
        user_id: UUID,
        document_ids: Optional[List[UUID]] = None,
        limit: int = 5,
        score_threshold: Optional[float] = None,
        vector: Optional[List[float]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant document chunks: vector or hybrid search, then -
        when RAG_RERANK is on - the first rag_rerank_pool candidates reordered
        by gpt-4o-mini (B6). `vector`: the query's embedding, when known.
        """
        if not settings.rag_rerank:
            return await self._candidates(query, user_id, document_ids, limit, score_threshold, vector)
        pool = max(limit, settings.rag_rerank_pool)
        candidates = await self._candidates(query, user_id, document_ids, pool, score_threshold, vector)
        return await rerank(query, candidates, limit)

    async def _candidates(
        self,
        query: str,
        user_id: UUID,
        document_ids: Optional[List[UUID]],
        limit: int,
        score_threshold: Optional[float],
        vector: Optional[List[float]] = None,
    ) -> List[Dict[str, Any]]:
        if not settings.rag_hybrid:
            results = await qdrant_store.search(
                query=query,
                user_id=user_id,
                document_ids=document_ids,
                limit=limit,
                score_threshold=score_threshold,
                vector=vector,
            )
            # Qdrant can return points from documents that no longer exist (a
            # fast delete race); keep the list, downstream filtering is cheap.
            return [r for r in results if r.get("content")]
        # Hybrid (H9): vector and BM25 rankings of a wider pool, merged by RRF.
        pool = max(limit * 3, 15)
        key = (str(user_id), tuple(sorted(str(d) for d in document_ids)) if document_ids else None)
        vector, index = await asyncio.gather(
            qdrant_store.search(query=query, user_id=user_id, document_ids=document_ids,
                                limit=pool, score_threshold=score_threshold, vector=vector),
            KeywordIndex.of(key, lambda: qdrant_store.keyword_chunks(user_id, document_ids)),
            return_exceptions=True,
        )
        if isinstance(vector, BaseException):
            raise vector
        vector = [r for r in vector if r.get("content")]
        if isinstance(index, BaseException):
            log.warning("Keyword search unavailable, vector search only: %s", index)
            return vector[:limit]
        keyword = index.ranking(query, pool)
        found = {r["id"]: r for r in vector}
        for chunk in keyword[:KEYWORD_ONLY_TOP]:
            found.setdefault(chunk["id"], {**chunk, "score": float(score_threshold or 0.0), "keyword_only": True})
        order = rrf_merge([[r["id"] for r in vector], [c["id"] for c in keyword]], k=settings.rag_rrf_k)
        return [found[i] for i in order if i in found][:limit]

    async def search_followup(
        self,
        query: str,
        user_id: UUID,
        previous: Optional[str] = None,
        document_ids: Optional[List[UUID]] = None,
        limit: int = 5,
        score_threshold: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Search that also understands follow-ups ("giải thích thêm ý 2",
        "cho ví dụ đi"): those words alone match nothing useful, the previous
        question + them does (measured on a real document: 0.40 off-topic vs
        0.65 on-topic). Both searches run at once and the best score of each
        chunk wins, so a question that changes topic still finds its own
        chunks first."""
        previous = (previous or "").strip()
        if not previous or previous == query.strip():
            return await self.search_documents(query, user_id, document_ids, limit, score_threshold)
        joined_query = f"{previous}\n{query}"
        # G 2.1: both queries embedded in one call ...
        vectors = await self._embed_queries([query, joined_query])
        alone, joined = await asyncio.gather(
            self.search_documents(query, user_id, document_ids, limit, score_threshold, vector=vectors[0]),
            self.search_documents(joined_query, user_id, document_ids, limit, score_threshold, vector=vectors[1]),
        )
        # ... and merged by rank (RRF), like the two halves of the hybrid
        # search: merging by raw vector score dropped the keyword ranking
        # (a keyword-only chunk carries the cutoff as its score, so it sank).
        # Equal rank (each search's own best) -> the higher score first.
        found: Dict[str, Dict[str, Any]] = {}
        totals: Dict[str, float] = {}
        for ranking in (alone, joined):
            for rank, result in enumerate(ranking, 1):
                key = str(result.get("id") or result.get("content"))
                totals[key] = totals.get(key, 0.0) + 1.0 / (settings.rag_rrf_k + rank)
                if key not in found or result.get("score", 0) > found[key].get("score", 0):
                    found[key] = result
        order = sorted(totals, key=lambda key: (-round(totals[key], 12), -found[key].get("score", 0)))
        return [found[key] for key in order][:limit]

    @staticmethod
    async def _embed_queries(texts: List[str]) -> List[Optional[List[float]]]:
        """The queries' embeddings in one call (a person is waiting)."""
        return await qdrant_store.embedding.embed(texts, interactive=True)

    @staticmethod
    def _index_of(result: Dict[str, Any]) -> Optional[int]:
        """The chunk's position in its document (search results carry it as
        "page", whole-document listings as "chunk_index")."""
        value = result.get("chunk_index", result.get("page"))
        return value if isinstance(value, int) else None

    @classmethod
    def new_part(cls, before: str, after: str) -> str:
        """What chunk `after` adds to its neighbour `before`: without the
        text they share (chunks overlap) and without repeating the page
        marker. Starts with a line break when nothing was shared."""
        marker = re.match(r"\[Trang (\d+)\]\n", after)
        if marker:
            pages = cls._PAGE_MARKER.findall(before)
            if pages and pages[-1] == marker.group(1):
                after = after[marker.end():]
        for size in range(min(len(before), len(after), 600), 19, -1):
            if before.endswith(after[:size]):
                return after[size:]
        return "\n" + after

    @classmethod
    def _join(cls, before: str, after: str) -> str:
        """Two neighbouring chunks as one text (see new_part)."""
        return before + cls.new_part(before, after)

    def stitch(self, search_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """G 2.2: neighbouring chunks of one document (chunk i and i+1, both
        found) become one passage in page order, the overlap they share said
        once; passages keep the order of their best chunk. A figure chunk
        stays on its own."""
        by_key: Dict[tuple, Dict[str, Any]] = {}
        for result in search_results:
            index = self._index_of(result)
            if index is not None and not result.get("figure") and result.get("document_id"):
                by_key.setdefault((str(result["document_id"]), index), result)
        used: set = set()
        passages: List[Dict[str, Any]] = []
        for result in search_results:
            index = self._index_of(result)
            key = (str(result.get("document_id")), index)
            if id(result) in used or key in used:
                continue
            if key not in by_key or by_key[key] is not result:
                used.add(id(result))
                passages.append({"document_name": result.get("document_name"), "content": result.get("content", "")})
                continue
            first = last = index
            while (key[0], first - 1) in by_key and (key[0], first - 1) not in used:
                first -= 1
            while (key[0], last + 1) in by_key and (key[0], last + 1) not in used:
                last += 1
            text = ""
            for position in range(first, last + 1):
                part = by_key[(key[0], position)]
                used.add((key[0], position))
                used.add(id(part))
                text = self._join(text, part.get("content", "")) if text else part.get("content", "")
            passages.append({"document_name": result.get("document_name"), "content": text})
        return passages

    def build_context(
        self,
        query: str,
        search_results: List[Dict[str, Any]]
    ) -> str:
        """
        Build context string from search results for LLM (neighbouring chunks
        stitched into one passage - see stitch).
        """
        if not search_results:
            return ""

        context_parts = []
        context_parts.append("=== TÀI LIỆU THAM KHẢO ===\n")

        for i, passage in enumerate(self.stitch(search_results), 1):
            pages = sorted({int(n) for n in self._PAGE_MARKER.findall(passage["content"])})
            where = (f"{pages[0]}–{pages[-1]}" if len(pages) > 1 else str(pages[0])) if pages else "không rõ"
            context_parts.append(f"\n[Tài liệu {i}]")
            context_parts.append(f"Tên: {passage.get('document_name') or 'N/A'}")
            context_parts.append(f"Trang: {where}")
            context_parts.append(f"Nội dung: {passage['content']}")

        return "\n".join(context_parts)

    def extract_sources(
        self,
        search_results: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Extract source citations from search results."""
        sources = []
        for result in search_results:
            sources.append({
                "document_id": result.get("document_id"),
                "document_name": result.get("document_name"),
                "page": self._page_of(result),
                "chunk_id": result.get("id"),
                # Relative path of the stored figure when this chunk is a
                # figure caption; the UI builds the /api/documents/figures URL.
                "figure": result.get("figure"),
                "content_preview": (
                    result.get("content", "")[:200] + "..."
                    if len(result.get("content", "")) > 200
                    else result.get("content", "")
                )
            })
        return sources
