"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, Loader2, PencilLine, Plus, RefreshCw, ScanText, Sparkles, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ConfirmReadings, pagesToConfirm } from "./exam-confirm";
import { ExamFilePicker } from "./exam-files";
import { ExamResult, ExamStatus } from "./exam-result";
import { examApi, type Submission, type SubmissionSummary } from "../services/exam-api";
import { useGradingWatch } from "../services/use-grading-watch";

type Mode = "on_paper" | "separate";

/** "Làm ngay trên đề": one sheet, printed questions and circled / written work. */
function OnPaperPicture() {
  return (
    <svg viewBox="0 0 64 48" width="64" height="48" aria-hidden="true">
      <rect x="18" y="4" width="28" height="40" rx="2" fill="#fff" stroke="currentColor" strokeWidth="2" />
      <path d="M23 12h18M23 20h18M23 28h18M23 36h12" stroke="var(--ink-2)" strokeWidth="2" />
      <circle cx="26" cy="20" r="4" fill="none" stroke="#2546a8" strokeWidth="2" />
      <circle cx="36" cy="28" r="4" fill="none" stroke="#2546a8" strokeWidth="2" />
    </svg>
  );
}

/** "Đề và bài làm riêng": the question paper and a separate sheet of work. */
function SeparatePicture() {
  return (
    <svg viewBox="0 0 64 48" width="64" height="48" aria-hidden="true">
      <rect x="4" y="6" width="24" height="34" rx="2" fill="#fff" stroke="currentColor" strokeWidth="2" />
      <path d="M9 14h14M9 20h14M9 26h10" stroke="var(--ink-2)" strokeWidth="2" />
      <rect x="34" y="8" width="24" height="34" rx="2" fill="#fff" stroke="currentColor" strokeWidth="2" />
      <path d="M39 16c3-2 6 2 9 0s5-2 6 0M39 23c3-2 6 2 9 0M39 30c4-2 7 2 12 0" stroke="#2546a8" strokeWidth="2" fill="none" />
    </svg>
  );
}

const MODES: [Mode, () => React.ReactElement, string, string][] = [
  ["on_paper", OnPaperPicture, "Làm ngay trên đề", "Khoanh / viết trên tờ đề. Mỗi ảnh có cả đề và bài làm."],
  ["separate", SeparatePicture, "Đề và bài làm riêng", "Bài làm trên giấy riêng. Chụp đề và bài làm riêng."],
];

function when(created: string): string {
  const at = new Date(created + (created.endsWith("Z") ? "" : "Z"));
  const time = at.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  if (at.toDateString() === today.toDateString()) return `Hôm nay ${time}`;
  // dd/mm written out: vi-VN in Chrome joins day and month with "-"
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getDate())}/${pad(at.getMonth() + 1)} ${time}`;
}

/**
 * Chấm bài (plan S3, 06/12/2026): "Nộp bài mới" on the left - pick one way of
 * handing in, then only its upload fields; "Bài đã nộp" on the right - each
 * row says where the paper is and carries its own action (check the
 * readings, see the result). A result opens in place of both, with a way back.
 */
export function PersonalExams() {
  const [exam, setExam] = useState<File[]>([]);
  const [answer, setAnswer] = useState<File[]>([]);
  const [official, setOfficial] = useState<File[]>([]);
  const [showOfficial, setShowOfficial] = useState(false);
  const [mode, setMode] = useState<Mode>("on_paper");
  const [combined, setCombined] = useState<File[]>([]);
  // The paper being followed while it is read / graded (polled), or the one shown as a result.
  const [result, setResult] = useState<Submission | null>(null);
  const [showing, setShowing] = useState(false);
  // The paper whose readings are being checked (full-screen check).
  const [checking, setChecking] = useState<{ submission: Submission; mode: "review" | "edit" } | null>(null);
  const [history, setHistory] = useState<SubmissionSummary[] | null>(null);
  const [busy, setBusy] = useState<"grade" | "open" | "retry" | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [listError, setListError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [retryError, setRetryError] = useState("");
  const [deleting, setDeleting] = useState<SubmissionSummary | null>(null);
  const [removing, setRemoving] = useState(false);
  // The check opens by itself once per paper, when its reading has just finished.
  const opened = useRef(new Set<string>());

  useEffect(() => {
    let current = true;
    examApi.history().then((items) => {
      if (current) setHistory((previous) => previous
        ? [...previous, ...items.filter((item) => !previous.some((saved) => saved.id === item.id))]
        : items);
    }).catch((err: unknown) => {
      if (current) setHistoryError(err instanceof Error ? err.message : "Không tải được lịch sử.");
    });
    return () => { current = false; };
  }, []);

  function remember(next: Submission) {
    setHistory((previous) => previous?.map((item) => item.id === next.id ? next : item) ?? null);
  }

  // Reading and grading run in the background: the followed paper is asked about until done.
  useGradingWatch(result, (next) => {
    setResult((current) => current?.id === next.id ? next : current);
    remember(next);
    if (next.state === "awaiting_review" && !opened.current.has(next.id)) {
      opened.current.add(next.id);
      setChecking({ submission: next, mode: "review" });
    }
  });

  // Readings confirmed or the paper graded again: follow the new version.
  function updated(next: Submission) {
    setResult(next);
    remember(next);
    setChecking(null);
  }

  async function grade(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy("grade");
    setError("");
    try {
      const submission = mode === "on_paper"
        ? await examApi.personal([], [], official, combined)
        : await examApi.personal(exam, answer, official);
      setResult(submission);
      setShowing(false);
      setHistory((previous) => [submission, ...(previous ?? [])]);
      setHistoryError("");
      setExam([]); setAnswer([]); setCombined([]); setOfficial([]); setShowOfficial(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa chấm được bài thi.");
    } finally {
      setBusy(null);
    }
  }

  async function load(id: string): Promise<Submission | null> {
    setOpening(id);
    setListError("");
    try {
      return await examApi.submission(id);
    } catch (err) {
      setListError(err instanceof Error ? err.message : "Không tải được bài này.");
      return null;
    } finally {
      setOpening(null);
    }
  }

  async function check(id: string) {
    const submission = await load(id);
    if (!submission) return;
    remember(submission);
    setResult(submission);
    opened.current.add(id);
    setChecking(submission.state === "awaiting_review" ? { submission, mode: "review" } : null);
    if (submission.state !== "awaiting_review") setShowing(true);
  }

  async function show(id: string) {
    const submission = await load(id);
    if (!submission) return;
    remember(submission);
    setResult(submission);
    setRetryError("");
    setShowing(true);
  }

  async function remove(item: SubmissionSummary) {
    setRemoving(true);
    setListError("");
    try {
      await examApi.remove(item.id);
      setHistory((previous) => previous?.filter((saved) => saved.id !== item.id) ?? null);
      setResult((current) => current?.id === item.id ? null : current);
    } catch (err) {
      setListError(err instanceof Error ? err.message : "Chưa xóa được bài này.");
    } finally {
      setRemoving(false);
      setDeleting(null);
    }
  }

  async function regrade(submission: Submission) {
    setBusy("retry");
    setRetryError("");
    try {
      updated(await examApi.regradePersonal(submission));
    } catch (err) {
      setRetryError(err instanceof Error ? err.message : "Chưa chấm lại được bài.");
    } finally {
      setBusy(null);
    }
  }

  const checkLayer = checking ? (
    <ConfirmReadings
      key={`${checking.submission.id}-${checking.submission.revision}-${checking.mode}`}
      bare submission={checking.submission} mode={checking.mode}
      onUpdated={(next) => { updated(next); }}
      onCancel={() => setChecking(null)}
    />
  ) : null;

  if (showing && result) {
    const canEdit = (result.state === "graded" || result.state === "needs_review") && result.analysis.pages.length > 0;
    return (
      <div className="exam-result-view space-y-4">
        <button type="button" className="link-btn back-link" onClick={() => setShowing(false)}>
          <ArrowLeft className="size-4" aria-hidden /> Bài đã nộp
        </button>
        <section className="panel space-y-4" aria-label="Kết quả chấm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="meta grow">{when(result.created_at)}{result.title ? ` · ${result.title}` : ""}</span>
            {canEdit ? (
              <Button type="button" variant="outline" size="sm" onClick={() => setChecking({ submission: result, mode: "edit" })}>
                <PencilLine aria-hidden /> Sửa bản đọc và chấm lại
              </Button>
            ) : null}
          </div>
          {result.state === "needs_review" || result.state === "failed" ? (
            <div>
              <Button type="button" variant="outline" disabled={!!busy} onClick={() => void regrade(result)}>
                <RefreshCw aria-hidden className={busy === "retry" ? "animate-spin" : undefined} />
                {busy === "retry" ? "Đang chấm lại…" : "Chấm lại bài đã tải"}
              </Button>
              {retryError ? <p role="alert" className="error-box mt-2">{retryError}</p> : null}
            </div>
          ) : null}
          {result.state !== "grading" && pagesToConfirm(result.analysis.pages, "unsure").length ? (
            <ConfirmReadings key={`${result.id}-${result.revision}`} submission={result} mode="unsure" disabled={!!busy} onUpdated={updated} />
          ) : null}
          <ExamResult result={result} />
        </section>
        {checkLayer}
      </div>
    );
  }

  const ready = mode === "separate" ? exam.length > 0 && answer.length > 0 : combined.length > 0;
  return (
    <div className="exam-cols">
      <section className="panel" aria-labelledby="new-paper">
        <h2 id="new-paper">Nộp bài mới</h2>
        <form onSubmit={grade} className="space-y-3">
          <fieldset disabled={!!busy}>
            <legend className="step-title">1. Bạn làm bài ở đâu?</legend>
            <div className="mode-tiles">
              {MODES.map(([value, Picture, title, note]) => (
                <label key={value} className={`mode-tile${mode === value ? " is-on" : ""}`}>
                  <input type="radio" name="exam-mode" className="sr-only" checked={mode === value} onChange={() => setMode(value)} />
                  <Picture />
                  <b>{title}</b>
                  <small>{note}</small>
                  <span className="mode-dot" aria-hidden="true" />
                </label>
              ))}
            </div>
          </fieldset>
          <p className="step-title">2. Tải ảnh</p>
          {mode === "separate" ? (
            <>
              <ExamFilePicker label="Đề thi" tone="cover-cyan" files={exam} onChange={setExam} disabled={!!busy} />
              <ExamFilePicker label="Bài làm" tone="cover-violet" files={answer} onChange={setAnswer} disabled={!!busy} />
            </>
          ) : (
            <ExamFilePicker label="Ảnh bài làm trên đề" tone="cover-violet" files={combined} onChange={setCombined} disabled={!!busy} />
          )}
          {showOfficial || official.length ? (
            <ExamFilePicker label="Đáp án hoặc barem chính thức" tone="cover-amber" files={official} onChange={setOfficial} optional disabled={!!busy} />
          ) : (
            <button type="button" className="link-btn" disabled={!!busy} onClick={() => setShowOfficial(true)}>
              <Plus className="size-4" aria-hidden /> Thêm đáp án chính thức (không bắt buộc)
            </button>
          )}
          <Button type="submit" className="w-full" disabled={!!busy || !ready}>
            <Sparkles aria-hidden /> {busy === "grade" ? "Đang tải bài lên…" : "Nhận diện và chấm bài"}
          </Button>
        </form>
        <p className="meta mt-2">PDF, PNG hoặc JPEG · tối đa 8 MB mỗi tệp, 12 trang mỗi lượt.</p>
        {error ? <p role="alert" className="error-box mt-3">{error}</p> : null}
      </section>

      <section className="panel" aria-labelledby="papers">
        <h2 id="papers">Bài đã nộp</h2>
        {historyError ? <p className="meta" role="status">{historyError}</p> : null}
        {history === null && !historyError ? <p className="meta" role="status">Đang tải…</p> : null}
        {history?.length === 0 ? <p className="meta">Chưa có bài nào. Nộp bài ở bên trái để AI chấm.</p> : null}
        {listError ? <p role="alert" className="error-box">{listError}</p> : null}
        <ul className="paper-list">
          {history?.map((item) => {
            const live = item.state === "grading" || item.state === "awaiting_review";
            const loading = opening === item.id;
            return (
              <li key={item.id} className={`paper-row${live ? " is-live" : ""}`}>
                <div className="paper-text">
                  <b>{when(item.created_at)}</b>
                  {item.title ? <small>{item.title}</small> : null}
                  {item.state === "grading" ? (
                    <small className="paper-busy">
                      <Loader2 className="inline size-3.5 animate-spin" aria-hidden /> AI đang đọc và chấm… Bạn có thể rời trang này.
                    </small>
                  ) : item.state === "awaiting_review" ? (
                    <small className="paper-ok">AI đã đọc xong · cần bạn xem bản đọc</small>
                  ) : null}
                </div>
                {(item.state === "graded" || item.state === "needs_review") && item.correct_count != null && item.question_count != null ? (
                  <span className="paper-score" aria-label={`${item.correct_count} trên ${item.question_count} câu đúng`}>
                    {item.correct_count}/{item.question_count}
                  </span>
                ) : item.state === "grading" ? null : <ExamStatus state={item.state} />}
                {item.state === "awaiting_review" ? (
                  <Button type="button" size="sm" disabled={!!opening} onClick={() => void check(item.id)}>
                    <ScanText aria-hidden /> {loading ? "Đang mở…" : "Kiểm tra bản đọc"}
                  </Button>
                ) : item.state === "grading" ? null : (
                  <Button type="button" variant="outline" size="sm" disabled={!!opening} onClick={() => void show(item.id)}>
                    {loading ? "Đang mở…" : "Xem kết quả"}
                  </Button>
                )}
                <Button
                  type="button" variant="ghost" size="icon" disabled={!!opening}
                  aria-label={`Xóa bài ${when(item.created_at)}`} title="Xóa bài" onClick={() => setDeleting(item)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </li>
            );
          })}
        </ul>
      </section>
      <Dialog open={deleting !== null} onOpenChange={(open) => { if (!open && !removing) setDeleting(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Xóa bài đã nộp?</DialogTitle>
            <DialogDescription>
              Bài nộp {deleting ? when(deleting.created_at) : ""}, ảnh, kết quả chấm và các lỗi đã ghi từ bài này sẽ bị xóa.
              Hành động này không thể hoàn tác.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" disabled={removing} onClick={() => setDeleting(null)}>Hủy</Button>
            <Button variant="destructive" disabled={removing} onClick={() => { if (deleting) void remove(deleting); }}>
              {removing ? "Đang xóa…" : "Xóa bài"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {checkLayer}
    </div>
  );
}
