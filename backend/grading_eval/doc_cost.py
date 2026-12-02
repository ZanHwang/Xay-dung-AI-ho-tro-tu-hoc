"""What processing a document costs: AI calls, tokens, USD and seconds per
step (OCR of scanned pages, figure captions, embedding), for real PDFs.

Runs the app's own processing code (DocumentService._read_pdf, the same
chunking, OCR and caption calls, EmbeddingProvider) on PDFs from a folder,
with every OpenAI call recorded and priced (run_typed.Recording / cost).

Touches nothing shared: files go to a temporary folder (never R2), chunks
are embedded but NOT stored in Qdrant, nothing is written to the database.
Not measured here: the Qdrant upload and the topic detection that follows
(Lộ trình) - the time below is the AI part of processing.

--estimate: no AI call at all (free) - counts pages, scanned pages and
figures, and estimates the cost from the measured OCR price.

Calls the real OpenAI API with the key in backend/.env (except --estimate)
- ask the owner first. Results go OUTSIDE the repo:
    python -m grading_eval.doc_cost <pdf dir> <results dir> [--repeats 1] [--estimate]
"""
import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from app.ai import embedding as embedding_module
from app.ai import vision
from app.ai.document_processor import PdfFile, chunk_text
from app.ai.embedding import EmbeddingProvider
from app.ai.stage import AI_STAGE
from app.config import settings
from app.services import document_service
from app.services.document_service import DocumentService, RunCache
from app.services.storage import LocalStorage, storage
from grading_eval.run_typed import CALLS, TAG, Recording, cost, cost_by_stage

# Measured 02/12/2026 (grading_eval/ocr_docs.py, gpt-4o at 150 DPI): one
# scanned page. Figure captions (gpt-4o-mini) are a guess until measured.
EST_OCR_USD_PER_PAGE = 0.013
EST_CAPTION_USD = 0.001

STAGE_NAMES = {"ocr-trang": "OCR trang scan", "mo-ta-hinh": "Mô tả hình", "embedding": "Embedding"}


class _RecordingAsyncClient:
    """httpx.AsyncClient used by EmbeddingProvider (`async with ... as c`),
    recording each call like Recording does for the chat/vision client."""

    def __init__(self, real_cls, *args, **kwargs):
        self._client = real_cls(*args, **kwargs)

    async def __aenter__(self):
        await self._client.__aenter__()
        return Recording(self._client)

    async def __aexit__(self, *exc):
        return await self._client.__aexit__(*exc)


class _HttpxForEmbedding:
    """Stands in for `httpx` inside app.ai.embedding only: AsyncClient records
    its calls, everything else (errors, Response) is the real httpx. Replacing
    httpx.AsyncClient itself would also change the shared chat/vision
    connection (llm._http creates it lazily) for the whole process."""

    def __init__(self, real):
        self._real = real

    def AsyncClient(self, *args, **kwargs):  # noqa: N802 - mirrors httpx
        return _RecordingAsyncClient(self._real.AsyncClient, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _install_recording() -> None:
    """Record every OpenAI call, each labelled with its processing step."""
    real_http = vision._http
    vision._http = lambda: Recording(real_http())
    embedding_module.httpx = _HttpxForEmbedding(embedding_module.httpx)

    real_ocr, real_caption = document_service.ocr_page, document_service.caption_figure

    async def ocr(png):
        AI_STAGE.set("ocr-trang")
        return await real_ocr(png)

    async def caption(image, mime="image/png"):
        AI_STAGE.set("mo-ta-hinh")
        return await real_caption(image, mime)

    document_service.ocr_page = ocr
    document_service.caption_figure = caption


def _isolate(tmp: Path) -> None:
    """Files to a temporary folder, no database, no deletion checks."""
    storage._backend = LocalStorage(str(tmp))

    async def still_there(self, document_id):
        return None

    DocumentService._still_there = still_there
    DocumentService._set_status = lambda self, *a, **k: {}


def classify(data: bytes) -> dict:
    """Pages, text / scanned pages and figures of a PDF - no AI call."""
    pdf = PdfFile(data)
    try:
        pages = pdf.pages()
        scanned = [n for n, text, needs_ocr in pages if needs_ocr and pdf.is_scan(n, text)]
        figures = pdf.figures(set(scanned))
        text_chars = sum(len(text) for n, text, _ in pages if n not in scanned)
        return {"pages": len(pages), "scanned": len(scanned), "figures": len(figures), "text_chars": text_chars}
    finally:
        pdf.close()


async def process_once(path: Path, run: int) -> dict:
    """One processing of one PDF; the calls it made are tagged `name#run`."""
    TAG.set(f"{path.name}#{run}")
    data = path.read_bytes()
    user_id, document_id = uuid.uuid4(), uuid.uuid4()  # fresh: no cached results
    service = DocumentService(None)
    started = time.perf_counter()
    pdf = PdfFile(data)
    try:
        result = await service._read_pdf(document_id, user_id, pdf, RunCache(user_id, document_id))
    finally:
        pdf.close()
    read_seconds = time.perf_counter() - started
    AI_STAGE.set("embedding")
    started = time.perf_counter()
    if result.chunks:
        await EmbeddingProvider().embed_batched(result.chunks)
    embed_seconds = time.perf_counter() - started
    return {
        "file": path.name, "run": run, "pages": classify(data)["pages"],
        "scanned": result.ocr_total, "ocr_failed": result.ocr_failed, "ocr_truncated": result.ocr_truncated,
        "figures": result.figure_total, "figure_failed": result.figure_failed,
        "chunks": len(result.chunks), "chunk_chars": sum(len(c) for c in result.chunks),
        "read_seconds": round(read_seconds, 1), "embed_seconds": round(embed_seconds, 1),
        "seconds": round(read_seconds + embed_seconds, 1), "notice": result.problem(),
    }


def _usd(value: float) -> str:
    return f"{value:.4f}".replace(".", ",")


def _sec(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def report(result: dict) -> str:
    rows, calls = result["rows"], result["calls"]
    lines = [
        "# Đo chi phí và thời gian xử lý tài liệu", "",
        f"Lúc chạy: {result['when']} · {len({r['file'] for r in rows})} tài liệu × {result['repeats']} lần · "
        f"{len(calls)} lượt gọi AI · {_usd(result['cost_usd'])} USD", "",
        f"Mô hình: OCR `{result['models']['ocr']}`, mô tả hình `{result['models']['caption']}`, embedding "
        f"`{result['models']['embedding']}`. Thời gian = phần AI của xử lý (đọc trang, mô tả hình, embedding), "
        "chưa gồm tải lên Qdrant và tìm chủ đề Lộ trình. Mỗi lần chạy là một tài liệu mới (không dùng kết quả cũ).", "",
        "## Từng tài liệu (trung bình các lần chạy)", "",
        "| Tài liệu | Trang | Trang scan | Bị cắt | Hình | Đoạn | Lượt gọi AI | USD | USD / trang | Giây (đọc) | Giây (embedding) | Giây (tổng) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    by_file: dict = {}
    for row in rows:
        by_file.setdefault(row["file"], []).append(row)
    for name, group in sorted(by_file.items()):
        mine = [c for c in calls if c["tag"].rsplit("#", 1)[0] == name]
        runs = len(group)
        usd = cost(mine) / runs
        first = group[0]
        lines.append(
            f"| {name} | {first['pages']} | {first['scanned']} | {first['ocr_truncated']} | {first['figures']} | "
            f"{first['chunks']} | {len(mine) / runs:.0f} | {_usd(usd)} | {_usd(usd / max(first['pages'], 1))} | "
            f"{_sec(statistics.fmean(r['read_seconds'] for r in group))} | "
            f"{_sec(statistics.fmean(r['embed_seconds'] for r in group))} | "
            f"{_sec(statistics.fmean(r['seconds'] for r in group))} |"
        )
    lines += ["", "## Chi phí theo bước (mọi tài liệu, mọi lần chạy)", "",
              "| Bước | Lượt gọi | Token vào | Token ra | USD | Giây gọi AI (cộng dồn) |", "|---|---|---|---|---|---|"]
    for stage, row in cost_by_stage(calls).items():
        seconds = sum(c["seconds"] for c in calls if c.get("stage") == stage)
        lines.append(f"| {STAGE_NAMES.get(stage, stage)} | {row['calls']} | {row['in']} | {row['out']} | "
                     f"{_usd(row['usd'])} | {_sec(seconds)} |")
    notices = [f"- {r['file']} (lần {r['run']}): {r['notice']}" for r in rows if r["notice"]]
    if notices:
        lines += ["", "## Thông báo của app", "", *notices]
    return "\n".join(lines) + "\n"


def estimate_report(rows: list[dict]) -> str:
    lines = [
        "# Ước tính chi phí xử lý tài liệu (không gọi AI)", "",
        f"OCR {_usd(EST_OCR_USD_PER_PAGE)} USD/trang scan (đã đo 02/12), mô tả hình ~{_usd(EST_CAPTION_USD)} USD/hình "
        "(chưa đo). Embedding gần như 0.", "",
        "| Tài liệu | Trang | Trang scan (sẽ OCR) | Hình (sẽ mô tả) | Ký tự chữ sẵn | USD ước tính |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        usd = row["scanned"] * EST_OCR_USD_PER_PAGE + row["figures"] * EST_CAPTION_USD
        lines.append(f"| {row['file']} | {row['pages']} | {row['scanned']} | {row['figures']} | "
                     f"{row['text_chars']} | {_usd(usd)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_dir")
    parser.add_argument("results_dir")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--estimate", action="store_true", help="no AI call: count pages / figures and estimate")
    parser.add_argument("--caption-model", default=None, help="G 1.2: model of figure captions (default: the app's)")
    parser.add_argument("--caption-detail", default=None, choices=["low", "high", "auto"],
                        help="G 1.2: image detail of figure captions")
    parser.add_argument("--shared-cache", action="store_true",
                        help="G 1.3: keep the shared OCR / caption cache on (a repeat then reads nothing again)")
    args = parser.parse_args()
    if args.caption_model is not None:
        settings.caption_model = args.caption_model
    if args.caption_detail is not None:
        settings.caption_detail = "" if args.caption_detail == "auto" else args.caption_detail
    if not args.shared_cache:
        from app.services.document_service import SharedCache

        async def miss(*_args):
            return None

        SharedCache.ocr = SharedCache.caption = SharedCache.set_ocr = SharedCache.set_caption = staticmethod(miss)
    pdfs = sorted(Path(args.pdf_dir).glob("*.pdf"))
    if not pdfs:
        raise SystemExit("Không có file PDF nào trong thư mục.")
    out = Path(args.results_dir) / f"{datetime.now():%Y%m%d-%H%M}-tai-lieu{'-uoc-tinh' if args.estimate else ''}"

    if args.estimate:
        rows = [{"file": p.name, **classify(p.read_bytes())} for p in pdfs]
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.md").write_text(estimate_report(rows), encoding="utf-8")
        print(estimate_report(rows))
        print(f"-> {out}")
        return

    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set (backend/.env).")
    _install_recording()
    with tempfile.TemporaryDirectory() as tmp:
        _isolate(Path(tmp))

        async def all_runs():
            rows = []
            for path in pdfs:  # one document at a time, as one upload would run
                for run in range(1, args.repeats + 1):
                    rows.append(await process_once(path, run))
            return rows

        rows = asyncio.run(all_runs())
    result = {
        "when": datetime.now().isoformat(timespec="seconds"), "repeats": args.repeats,
        "models": {"ocr": settings.ocr_model, "caption": settings.caption_model or settings.vision_model,
                   "caption_detail": settings.caption_detail or "auto", "embedding": settings.openai_embedding_model},
        "cost_usd": cost(CALLS), "rows": rows, "calls": CALLS,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(result), encoding="utf-8")
    print(report(result))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
