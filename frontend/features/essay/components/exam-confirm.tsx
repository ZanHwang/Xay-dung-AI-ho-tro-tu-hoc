"use client";

import { useState } from "react";
import { CheckCheck, Wand2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { examApi, type PageReading, type Submission } from "../services/exam-api";
import { OriginalFile, fileRoles } from "./exam-files";

/** Most characters the server takes for one page reading. */
export const PAGE_TEXT_LIMIT = 18000;
/** Most characters of one "Nhờ AI sửa" request. */
export const FIX_REQUEST_LIMIT = 500;

/**
 * review: the AI has read the pages (once each) and waits for the learner to
 *   check every reading before grading;
 * unsure: an older result with pages the AI could not read;
 * edit: correct any reading after the result came out.
 */
export type ConfirmMode = "review" | "unsure" | "edit";

export function pagesToConfirm(pages: PageReading[], mode: ConfirmMode): PageReading[] {
  if (mode !== "unsure") return pages;
  return pages.filter((page) => !page.confirmed && !page.readable);
}

const pageKey = (page: PageReading) => `${page.role}|${page.file}|${page.page}`;

const titles: Record<ConfirmMode, [string, string]> = {
  review: ["Xem bản đọc trước khi chấm", "So bản AI đọc với ảnh gốc. Sửa chỗ sai (tự sửa hoặc nhờ AI sửa), rồi bấm “Xác nhận và chấm”."],
  unsure: ["Cần bạn xác nhận bản đọc", "AI chưa đọc rõ các trang dưới đây. Hãy so với ảnh, sửa nếu cần, rồi bấm xác nhận."],
  edit: ["Sửa bản đọc và chấm lại", "Sửa chỗ AI đọc sai so với ảnh, rồi chấm lại theo bản đã sửa."],
};

/** "Nhờ AI sửa": the learner says what is wrong, the AI rewrites the reading (text only). */
function AskAiToFix({ submission, text, disabled, onFixed }: {
  submission: Submission; text: string; disabled: boolean; onFixed: (text: string) => void;
}) {
  const [request, setRequest] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function fix() {
    setBusy(true);
    setError("");
    try {
      onFixed(await examApi.fixReading(submission, text, request.trim()));
      setRequest("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "AI chưa sửa được bản đọc.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-1">
      <label className="block space-y-1">
        <span className="text-sm font-medium">Nhờ AI sửa</span>
        <input
          className="input w-full text-sm" value={request} maxLength={FIX_REQUEST_LIMIT}
          placeholder="Ví dụ: câu 3 tôi viết 37,5 chứ không phải 375"
          disabled={busy || disabled}
          onChange={(event) => setRequest(event.currentTarget.value)}
        />
      </label>
      <Button type="button" variant="outline" size="sm" disabled={busy || disabled || !request.trim() || !text.trim()} onClick={() => void fix()}>
        <Wand2 aria-hidden /> {busy ? "AI đang sửa…" : "AI sửa"}
      </Button>
      <p className="meta">AI chỉ sửa chữ theo lời bạn, không xem lại ảnh. Kết quả hiện trong ô bản đọc để bạn xem lại.</p>
      {error ? <p role="alert" className="error-box">{error}</p> : null}
    </div>
  );
}

export function ConfirmReadings({
  submission, mode, disabled = false, onUpdated, onCancel,
}: {
  submission: Submission;
  mode: ConfirmMode;
  disabled?: boolean;
  onUpdated: (next: Submission) => void;
  onCancel?: () => void;
}) {
  const pages = pagesToConfirm(submission.analysis.pages, mode);
  const [texts, setTexts] = useState<Record<string, string>>(
    () => Object.fromEntries(pages.map((page) => [pageKey(page), page.text])),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!pages.length) return null;
  const empty = pages.some((page) => !(texts[pageKey(page)] ?? "").trim());
  const [title, note] = titles[mode];

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      onUpdated(await examApi.confirmPages(submission, pages.map((page) => ({
        role: page.role, file: page.file, page: page.page, text: (texts[pageKey(page)] ?? "").trim(),
      }))));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa gửi được bản đọc.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3 rounded-xl border p-3" aria-label="Xác nhận bản đọc">
      <div>
        <h4 className="font-semibold">{title}</h4>
        <p className="meta">{note}</p>
      </div>
      {pages.map((page) => {
        const key = pageKey(page);
        // A page read from a "combined" photo keeps the reading's role (exam / answer).
        const file = submission.files.find((item) => item.role === page.role && item.name === page.file)
          ?? submission.files.find((item) => item.role === "combined" && item.name === page.file);
        const text = texts[key] ?? "";
        const setText = (value: string) => setTexts((previous) => ({ ...previous, [key]: value }));
        return (
          <div key={key} className="space-y-2 rounded-lg bg-muted p-3">
            <p className="meta break-all">
              {fileRoles[page.role]} · {page.file} · Trang {page.page}
              {page.readable ? null : <span className="pill pill-amber ml-2">Chưa đọc rõ</span>}
            </p>
            {page.reading_note ? <p className="meta">AI ghi chú: {page.reading_note}</p> : null}
            <div className="grid gap-3 md:grid-cols-2">
              <div className="min-w-0">
                {file ? <OriginalFile submissionId={submission.id} file={file} /> : <p className="meta">Không tìm thấy tệp gốc.</p>}
              </div>
              <div className="min-w-0 space-y-2">
                <label className="block space-y-1">
                  <span className="text-sm font-medium">Bản AI đọc (sửa cho đúng với ảnh)</span>
                  <textarea
                    className="input min-h-40 w-full font-mono text-sm"
                    value={text}
                    maxLength={PAGE_TEXT_LIMIT}
                    disabled={busy || disabled}
                    onChange={(event) => setText(event.currentTarget.value)}
                  />
                </label>
                {!text.trim() ? <p className="meta">Hãy chép lại nội dung trang này.</p> : null}
                <AskAiToFix submission={submission} text={text} disabled={busy || disabled} onFixed={setText} />
              </div>
            </div>
          </div>
        );
      })}
      {error ? <p role="alert" className="error-box">{error}</p> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy || disabled || empty} onClick={() => void confirm()}>
          <CheckCheck aria-hidden /> {busy ? "Đang gửi…" : "Xác nhận và chấm"}
        </Button>
        {onCancel ? <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>Hủy</Button> : null}
      </div>
    </section>
  );
}
