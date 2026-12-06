"use client";

import { useState } from "react";
import { CheckCheck, ScanText, Wand2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { examApi, type PageReading, type Submission } from "../services/exam-api";
import { ReadingCheck, groupByImage, readingKey } from "./reading-check";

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

const pageKey = readingKey;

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

/**
 * A short card in the grading page, and the full-screen check (reading-check.tsx)
 * it opens: one photo at a time, each photo once - a "Làm trên đề" photo has a
 * tab for its printed questions and one for the handwriting. Opens by itself
 * when the AI has just read the pages (review) or the learner asked to edit;
 * closing keeps what was typed.
 */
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
  const [open, setOpen] = useState(mode !== "unsure");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!pages.length) return null;
  const groups = groupByImage(pages, submission.files);
  const empty = pages.some((page) => !(texts[pageKey(page)] ?? "").trim());
  const unclear = groups.filter((group) => group.readings.some((page) => !page.readable)).length;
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
      <p className="flex flex-wrap items-center gap-2">
        <span>{groups.length} ảnh cần xem</span>
        {unclear ? <span className="pill pill-amber">{unclear} ảnh AI chưa đọc rõ</span> : null}
      </p>
      {error && !open ? <p role="alert" className="error-box">{error}</p> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={disabled} onClick={() => setOpen(true)}>
          <ScanText aria-hidden /> Mở để kiểm tra
        </Button>
        <Button type="button" variant="outline" disabled={busy || disabled || empty} onClick={() => void confirm()}>
          <CheckCheck aria-hidden /> {busy ? "Đang gửi…" : "Xác nhận và chấm"}
        </Button>
        {onCancel ? <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>Hủy</Button> : null}
      </div>
      {open ? (
        <ReadingCheck
          submission={submission}
          groups={groups}
          title={title}
          note={note}
          texts={texts}
          onText={(key, value) => setTexts((previous) => ({ ...previous, [key]: value }))}
          textLimit={PAGE_TEXT_LIMIT}
          fixer={(text, onFixed) => <AskAiToFix submission={submission} text={text} disabled={busy || disabled} onFixed={onFixed} />}
          busy={busy || disabled}
          error={error}
          canConfirm={!empty}
          onConfirm={() => void confirm()}
          onClose={() => setOpen(false)}
        />
      ) : null}
    </section>
  );
}
