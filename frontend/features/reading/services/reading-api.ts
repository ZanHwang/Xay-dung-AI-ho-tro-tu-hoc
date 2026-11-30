/**
 * Reading workspace API service.
 *
 * Mirrors the backend /api/reading endpoints (see backend/app/routers/reading.py).
 * Every call goes through httpClient (session notice, Vietnamese errors).
 */
import { httpClient } from "@/services/http-client";
import type { MessageSource } from "@/features/tutor/types";

// Reuse the exact MessageSource type already defined in tutor/types.ts so the
// frontend and backend stay aligned without duplication.
export type ReadingSource = MessageSource;

export interface ReadingAnnotation {
  id: string;
  document_id: string;
  page: number | null;
  text: string;
  type: "note" | "highlight" | "summary";
  created_at: string;
}

export interface ReadingAskResult {
  answer: string;
  sources: ReadingSource[];
  figure_note: string | null;
  // Set when the question was a "summarize" request the backend routed to the
  // summarization engine (reads the PDF, not RAG); the summary is also saved
  // to the notes panel.
  kind?: string; // "summary"
  pages?: number[]; // [from_page, to_page] when kind === "summary"
}

// One row of the document-scoped Q&A history (its own table, NOT the Tutor
// conversation system).
export interface ReadingChatHistoryMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: ReadingSource[] | null;
  figure_note?: string | null;
  kind?: string | null; // "summary" when the answer was a summarize intent
  label?: string | null; // e.g. "Tóm tắt trang 1-26"
  created_at: string;
}

// ---------------------------------------------------------------------------
// Q&A
// ---------------------------------------------------------------------------

/**
 * Ask about this document, the answer shown as it is written:
 * `onStatus` while scanned pages / figures / parts are read, `onFigure` when
 * a figure was looked at, `onDelta` for each piece. Resolves with the whole
 * result. The server saves the question and its answer to the document's
 * history (and a summary to the notes panel) once the answer is complete.
 */
export async function askReadingQuestionStream(
  documentId: string,
  question: string,
  contextPages: number[] | undefined,
  handlers: { onStatus?: (text: string) => void; onFigure?: (note: string) => void; onDelta?: (text: string) => void },
): Promise<ReadingAskResult> {
  let result: ReadingAskResult | null = null;
  let failure: string | null = null;
  await httpClient.stream(
    `/reading/${encodeURIComponent(documentId)}/ask/stream`,
    { question, context_pages: contextPages ?? undefined },
    ({ event, data }) => {
      const body = (data ?? {}) as Record<string, unknown>;
      if (event === "status") handlers.onStatus?.(String(body.text ?? ""));
      else if (event === "figure") handlers.onFigure?.(String(body.figure_note ?? ""));
      else if (event === "delta") handlers.onDelta?.(String(body.text ?? ""));
      else if (event === "done") result = body as unknown as ReadingAskResult;
      else if (event === "error") failure = String(body.message ?? "") || "Không trả lời được. Thử lại.";
    },
  );
  if (failure) throw new Error(failure);
  if (!result) throw new Error("Mất kết nối khi đang trả lời. Thử lại.");
  return result;
}

// ---------------------------------------------------------------------------
// Per-document Q&A history (its own table - separate from the Tutor system)
// ---------------------------------------------------------------------------

export async function listReadingChatHistory(documentId: string): Promise<ReadingChatHistoryMessage[]> {
  return httpClient.get<ReadingChatHistoryMessage[]>(`/reading/${encodeURIComponent(documentId)}/chat-history`);
}

// ---------------------------------------------------------------------------
// Annotations
// ---------------------------------------------------------------------------

export async function listAnnotations(documentId: string): Promise<ReadingAnnotation[]> {
  return httpClient.get<ReadingAnnotation[]>(`/reading/${encodeURIComponent(documentId)}/annotations`);
}

export async function createAnnotation(
  documentId: string,
  body: { page?: number; text: string; type?: "note" | "highlight" },
): Promise<ReadingAnnotation> {
  return httpClient.post<ReadingAnnotation>(`/reading/${encodeURIComponent(documentId)}/annotations`, body);
}

export async function deleteAnnotation(documentId: string, annotationId: string): Promise<void> {
  await httpClient.delete(`/reading/${encodeURIComponent(documentId)}/annotations/${encodeURIComponent(annotationId)}`);
}
