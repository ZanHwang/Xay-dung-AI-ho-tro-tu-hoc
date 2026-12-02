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
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant document chunks: vector or hybrid search, then -
        when RAG_RERANK is on - the first rag_rerank_pool candidates reordered
        by gpt-4o-mini (B6).
        """
        if not settings.rag_rerank:
            return await self._candidates(query, user_id, document_ids, limit, score_threshold)
        pool = max(limit, settings.rag_rerank_pool)
        candidates = await self._candidates(query, user_id, document_ids, pool, score_threshold)
        return await rerank(query, candidates, limit)

    async def _candidates(
        self,
        query: str,
        user_id: UUID,
        document_ids: Optional[List[UUID]],
        limit: int,
        score_threshold: Optional[float],
    ) -> List[Dict[str, Any]]:
        if not settings.rag_hybrid:
            results = await qdrant_store.search(
                query=query,
                user_id=user_id,
                document_ids=document_ids,
                limit=limit,
                score_threshold=score_threshold,
            )
            # Qdrant can return points from documents that no longer exist (a
            # fast delete race); keep the list, downstream filtering is cheap.
            return [r for r in results if r.get("content")]
        # Hybrid (H9): vector and BM25 rankings of a wider pool, merged by RRF.
        pool = max(limit * 3, 15)
        key = (str(user_id), tuple(sorted(str(d) for d in document_ids)) if document_ids else None)
        vector, index = await asyncio.gather(
            qdrant_store.search(query=query, user_id=user_id, document_ids=document_ids,
                                limit=pool, score_threshold=score_threshold),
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
        alone, joined = await asyncio.gather(
            self.search_documents(query, user_id, document_ids, limit, score_threshold),
            self.search_documents(f"{previous}\n{query}", user_id, document_ids, limit, score_threshold),
        )
        best: Dict[str, Dict[str, Any]] = {}
        for result in alone + joined:
            key = str(result.get("id") or result.get("content"))
            if key not in best or result.get("score", 0) > best[key].get("score", 0):
                best[key] = result
        return sorted(best.values(), key=lambda r: r.get("score", 0), reverse=True)[:limit]

    def build_context(
        self,
        query: str,
        search_results: List[Dict[str, Any]]
    ) -> str:
        """
        Build context string from search results for LLM.
        """
        if not search_results:
            return ""

        context_parts = []
        context_parts.append("=== TÀI LIỆU THAM KHẢO ===\n")

        for i, result in enumerate(search_results, 1):
            context_parts.append(f"\n[Tài liệu {i}]")
            context_parts.append(f"Tên: {result.get('document_name', 'N/A')}")
            context_parts.append(f"Trang: {self._page_of(result) or 'không rõ'}")
            context_parts.append(f"Nội dung: {result.get('content', '')}")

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
