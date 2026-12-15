"use client";

import { useState } from "react";
import { ScanText, Wand2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { examApi, type CircledAnswer, type PageReading, type Submission } from "../services/exam-api";
import { ReadingCheck, doubtKey, groupByImage, hasContent, readingKey } from "./reading-check";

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
 * The full-screen check (reading-check.tsx): one photo at a time, each photo
 * once - a "Làm trên đề" photo has a tab for its printed questions and one for
 * the learner's work; an answer reading shows its circled answers as a table.
 * `bare`: only the check (opened from "Bài đã nộp" or "Sửa bản đọc"); closing
 * it calls onCancel. Otherwise a short card that opens it (pages the AI could
 * not read, on a result). Closing keeps what was typed while mounted.
 */
export function ConfirmReadings({
  submission, mode, disabled = false, bare = false, onUpdated, onCancel,
}: {
  submission: Submission;
  mode: ConfirmMode;
  disabled?: boolean;
  bare?: boolean;
  onUpdated: (next: Submission) => void;
  onCancel?: () => void;
}) {
  const pages = pagesToConfirm(submission.analysis.pages, mode);
  const [texts, setTexts] = useState<Record<string, string>>(
    () => Object.fromEntries(pages.map((page) => [pageKey(page), page.text])),
  );
  const [choices, setChoices] = useState<Record<string, CircledAnswer[]>>(
    () => Object.fromEntries(pages.filter((page) => page.role === "answer").map((page) => [pageKey(page), page.choices ?? []])),
  );
  const [looked, setLooked] = useState<Set<string>>(() => new Set());
  const [open, setOpen] = useState(bare);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!pages.length) return null;
  const groups = groupByImage(pages, submission.files);
  const empty = pages.some((page) => !hasContent(page, texts[pageKey(page)] ?? "", choices[pageKey(page)]));
  const [title, note] = titles[mode];

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      onUpdated(await examApi.confirmPages(submission, pages.map((page) => ({
        role: page.role, file: page.file, page: page.page, text: (texts[pageKey(page)] ?? "").trim(),
        ...(page.role === "answer" ? {
          choices: (choices[pageKey(page)] ?? []).map((row) => ({ label: row.label.trim(), selected_options: row.selected_options }))
            .filter((row) => row.label),
        } : {}),
        checked: (page.doubts ?? []).filter((item) => looked.has(doubtKey(page, item))).map((item) => item.label),
      }))));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa gửi được bản đọc.");
    } finally {
      setBusy(false);
    }
  }

  const check = open ? (
    <ReadingCheck
      submission={submission}
      groups={groups}
      title={title}
      note={note}
      texts={texts}
      onText={(key, value) => setTexts((previous) => ({ ...previous, [key]: value }))}
      choices={choices}
      onChoices={(key, rows) => setChoices((previous) => ({ ...previous, [key]: rows }))}
      looked={looked}
      onLooked={(key, done) => setLooked((previous) => {
        const next = new Set(previous);
        if (done) next.add(key); else next.delete(key);
        return next;
      })}
      textLimit={PAGE_TEXT_LIMIT}
      fixer={(text, onFixed) => <AskAiToFix submission={submission} text={text} disabled={busy || disabled} onFixed={onFixed} />}
      busy={busy || disabled}
      error={error}
      canConfirm={!empty}
      onConfirm={() => void confirm()}
      onClose={() => (bare ? onCancel?.() : setOpen(false))}
    />
  ) : null;
  if (bare) return check;

  return (
    <section className="space-y-3 rounded-xl border p-3" aria-label="Xác nhận bản đọc">
      <div>
        <h4 className="font-semibold">{title}</h4>
        <p className="meta">{note}</p>
      </div>
      <p>{groups.length} ảnh cần xem</p>
      {error && !open ? <p role="alert" className="error-box">{error}</p> : null}
      <Button type="button" disabled={disabled} onClick={() => setOpen(true)}>
        <ScanText aria-hidden /> Mở để kiểm tra
      </Button>
      {check}
    </section>
  );
}
