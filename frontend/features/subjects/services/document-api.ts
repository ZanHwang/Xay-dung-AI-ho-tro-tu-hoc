import { API_BASE_URL, ApiError, getAuthToken, httpClient, unauthorized } from "@/services/http-client";
import { errorMessage, NETWORK_ERROR } from "@/services/api-errors";
import { documentFiles } from "./blob-cache";

// =============================================================================
// Backend API Types
// =============================================================================

/** Mirrors backend DocumentResponse (see backend/app/schemas/document.py). */
export type DocumentStatus =
  | "uploading"
  | "uploaded"
  | "extracting"
  | "ocr_processing"
  | "chunking"
  | "embedding"
  | "ready"
  | "failed";

export interface ApiDocument {
  id: string;
  user_id: string;
  subject_id: string | null;
  filename: string;
  file_type: string;
  file_size: number | null;
  status: DocumentStatus;
  total_pages: number | null;
  metadata: string | null;
  error_message: string | null;
  // This document's own AI-detected topics, already ordered - used to group
  // "Tạo Quiz" chips and Lộ trình per document (see backend Document.topics).
  topics: string[];
  // Looking for those topics (Lộ trình): ready | empty (none found) |
  // pending | failed - with the reason when failed.
  topics_status?: "ready" | "empty" | "pending" | "failed";
  topics_error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  total: number;
  documents: ApiDocument[];
}

// =============================================================================
// Config
// =============================================================================

export const MAX_FILE_SIZE = 50 * 1024 * 1024; // 50MB - must match backend
// Keep in sync with backend/app/services/document_service.py ALLOWED_EXTENSIONS.
export const ALLOWED_EXTENSIONS = ["pdf"] as const;
export type AllowedExtension = (typeof ALLOWED_EXTENSIONS)[number];

// =============================================================================
// Validation helpers
// =============================================================================

export function getFileExtension(name: string): string {
  const idx = name.lastIndexOf(".");
  return idx === -1 ? "" : name.slice(idx + 1).toLowerCase();
}

export function isAllowedDocument(name: string, size: number): { ok: boolean; reason?: string } {
  if (size > MAX_FILE_SIZE) {
    return { ok: false, reason: `File vượt quá ${MAX_FILE_SIZE / (1024 * 1024)}MB.` };
  }
  const ext = getFileExtension(name);
  if (!ALLOWED_EXTENSIONS.includes(ext as AllowedExtension)) {
    return {
      ok: false,
      reason: `Định dạng .${ext || "?"} chưa được hỗ trợ. Chỉ nhận PDF — hãy chuyển file Word/PowerPoint sang PDF trước khi tải lên.`,
    };
  }
  return { ok: true };
}

export function formatFileSize(size: number | null | undefined): string {
  const value = size ?? 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

// =============================================================================
// Document API Service
// =============================================================================

/**
 * List documents attached to a subject.
 * Calls `GET /api/documents?subject_id={id}`.
 */
export async function listDocuments(subjectId: string): Promise<ApiDocument[]> {
  const response: DocumentListResponse = await httpClient.get(
    `/documents/?subject_id=${encodeURIComponent(subjectId)}`,
  );
  return response.documents;
}

/**
 * Upload a single file to the backend.
 * An XMLHttpRequest rather than httpClient: only it reports upload progress
 * (fetch cannot). Its errors and 401 are handled the httpClient way.
 *
 * `subjectId` is optional: when omitted the document is uploaded standalone
 * (not attached to any subject), which is what chat attachments do - the file
 * is then indexed for RAG and can later be attached to a subject if wanted.
 */
export async function uploadDocument(
  subjectId: string | undefined,
  file: File,
  onProgress?: (percent: number) => void,
): Promise<ApiDocument> {
  // Validate before doing any network work.
  const validation = isAllowedDocument(file.name, file.size);
  if (!validation.ok) {
    throw new Error(validation.reason ?? "File không hợp lệ.");
  }

  const formData = new FormData();
  formData.append("file", file);
  if (subjectId) formData.append("subject_id", subjectId);

  return new Promise<ApiDocument>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}/documents/`);
    const token = getAuthToken();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);

    if (onProgress) {
      xhr.upload.addEventListener("progress", (event) => {
        if (event.lengthComputable && event.total > 0) {
          onProgress(Math.round((event.loaded / event.total) * 100));
        }
      });
    }

    // Same handling as httpClient: 401 ends the session (the app's notice),
    // errors read through the shared Vietnamese messages.
    xhr.onload = () => {
      let data: unknown = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // not JSON
      }
      if (xhr.status >= 200 && xhr.status < 300 && data) {
        if (onProgress) onProgress(100);
        resolve(data as ApiDocument);
        return;
      }
      if (xhr.status === 401) unauthorized("/documents/");
      reject(new ApiError(xhr.status >= 200 && xhr.status < 300 ? "Phản hồi từ máy chủ không hợp lệ." : errorMessage(data), xhr.status));
    };

    xhr.onerror = () => reject(new ApiError(NETWORK_ERROR, 0));
    xhr.onabort = () => reject(new Error("Đã hủy upload."));

    xhr.send(formData);
  });
}

/** Poll the status endpoint until the background RAG pipeline finishes. */
export async function waitForDocumentIndexed(documentId: string, timeoutMs = 600000): Promise<ApiDocument> {
  const deadline = Date.now() + timeoutMs;
  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  while (Date.now() < deadline) {
    const response = await httpClient.get<ApiDocument>(
      `/documents/${encodeURIComponent(documentId)}/status`,
    );
    if (response.status === "ready") return response;
    if (response.status === "failed") {
      throw new Error(response.error_message ?? "Không xử lý được tài liệu.");
    }
    await sleep(2000);
  }
  throw new Error("Tài liệu đang xử lý, vui lòng thử lại sau.");
}

/**
 * A document's file as a Blob. Kept for this page (blob-cache.ts): opening it
 * again - reader or preview - does not download it again.
 */
export async function downloadDocumentBlob(id: string): Promise<Blob> {
  const kept = documentFiles.get(id);
  if (kept) return kept;
  const blob = await httpClient.getBlob(`/documents/${encodeURIComponent(id)}/download`);
  documentFiles.set(id, blob);
  return blob;
}

/**
 * Delete a document by id.
 * Calls `DELETE /api/documents/{id}`.
 */
export async function removeDocument(id: string): Promise<void> {
  await httpClient.delete(`/documents/${encodeURIComponent(id)}`);
  documentFiles.delete(id);
}

/**
 * Re-queue processing for a document that failed or got stuck (e.g. the
 * background task died with the server process - process_document runs as
 * a bare `asyncio.create_task`, so it leaves no trace if the process
 * restarts mid-pipeline). Resets status to "uploaded" and starts over.
 * Calls `POST /api/documents/{id}/reprocess`.
 */
export async function reprocessDocument(id: string): Promise<ApiDocument> {
  documentFiles.delete(id);
  return httpClient.post<ApiDocument>(`/documents/${encodeURIComponent(id)}/reprocess`, {});
}

/** An extracted figure image of a document (auth-protected: an <img src>
 * cannot send the bearer header, so it is fetched as a Blob). */
export async function downloadDocumentFigure(documentId: string, filename: string): Promise<Blob> {
  return httpClient.getBlob(`/documents/${encodeURIComponent(documentId)}/figures/${encodeURIComponent(filename)}`);
}

/** Rasterized image of one page of the document's original PDF (Lộ trình
 * "Học" excerpts). Fetched as a Blob like downloadDocumentFigure. */
export async function downloadDocumentPage(documentId: string, pageNo: number): Promise<Blob> {
  return httpClient.getBlob(`/documents/${encodeURIComponent(documentId)}/pages/${pageNo}/image`);
}

// =============================================================================
// Public service object
// =============================================================================

/** Look for a document's Lộ trình topics again (after the AI failed or
 * found none), without processing the file again. */
export async function retryDocumentTopics(id: string): Promise<ApiDocument> {
  return httpClient.post<ApiDocument>(`/documents/${encodeURIComponent(id)}/topics/retry`, {});
}

export const documentApi = {
  list: listDocuments,
  upload: uploadDocument,
  download: downloadDocumentBlob,
  remove: removeDocument,
  reprocess: reprocessDocument,
  retryTopics: retryDocumentTopics,
};
