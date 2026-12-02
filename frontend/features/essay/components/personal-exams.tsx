"use client";

import { useEffect, useState, type FormEvent } from "react";
import { FileSearch, History, PencilLine, RefreshCw, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ConfirmReadings, pagesToConfirm } from "./exam-confirm";
import { ExamFilePicker } from "./exam-files";
import { ExamResult, ExamStatus } from "./exam-result";
import { examApi, type Submission, type SubmissionSummary } from "../services/exam-api";
import { useGradingWatch } from "../services/use-grading-watch";

export function PersonalExams() {
  const [exam, setExam] = useState<File[]>([]);
  const [answer, setAnswer] = useState<File[]>([]);
  const [official, setOfficial] = useState<File[]>([]);
  // Work on separate sheets, or done on the question paper itself.
  const [mode, setMode] = useState<"separate" | "on_paper">("separate");
  const [combined, setCombined] = useState<File[]>([]);
  const [result, setResult] = useState<Submission | null>(null);
  const [history, setHistory] = useState<SubmissionSummary[] | null>(null);
  const [busy, setBusy] = useState<"grade" | "history" | "retry" | null>(null);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [retryError, setRetryError] = useState("");
  // "Sửa bản đọc và chấm lại" is open.
  const [editing, setEditing] = useState(false);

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

  // Grading runs in the background: the open result follows it until done.
  useGradingWatch(result, (next) => {
    setResult((current) => current?.id === next.id ? next : current);
    setHistory((previous) => previous?.map((item) => item.id === next.id ? next : item) ?? null);
  });

  // A new version of the open submission (regraded, readings confirmed).
  function updated(next: Submission) {
    setResult(next);
    setHistory((previous) => previous?.map((item) => item.id === next.id ? next : item) ?? null);
    setEditing(false);
  }

  async function grade(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy("grade");
    setError("");
    setRetryError("");
    try {
      const submission = mode === "on_paper"
        ? await examApi.personal([], [], official, combined)
        : await examApi.personal(exam, answer, official);
      setResult(submission);
      setEditing(false);
      setHistory((previous) => [submission, ...(previous ?? [])]);
      setHistoryError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa chấm được bài thi.");
    } finally {
      setBusy(null);
    }
  }

  async function openSubmission(id: string) {
    setBusy("history");
    setError("");
    setRetryError("");
    try {
      setResult(await examApi.submission(id));
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được kết quả.");
    } finally {
      setBusy(null);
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

  return (
    <div className="two-col">
      <div className="panel-stack">
        <section className="panel">
          <h2>Bài cần chấm</h2>
          <form onSubmit={grade} className="space-y-3">
            <fieldset className="space-y-2" disabled={!!busy}>
              <legend className="mb-2 text-sm font-semibold">Bạn nộp bài kiểu nào?</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {([
                  ["separate", "Đề và bài làm riêng", "Ảnh/tệp đề và bài làm khác nhau"],
                  ["on_paper", "Làm ngay trên đề", "Mỗi ảnh có cả đề và bài làm"],
                ] as const).map(([value, title, note]) => (
                  <label key={value} className={`flex cursor-pointer items-start gap-2 rounded-xl border p-3 ${mode === value ? "border-[var(--accent)] bg-[var(--accent-soft)]" : ""}`}>
                    <input type="radio" name="exam-mode" className="mt-1" checked={mode === value} onChange={() => setMode(value)} />
                    <span><b className="block text-sm">{title}</b><small className="meta">{note}</small></span>
                  </label>
                ))}
              </div>
            </fieldset>
            {mode === "separate" ? (
              <>
                <ExamFilePicker label="Đề thi" tone="cover-cyan" files={exam} onChange={setExam} disabled={!!busy} />
                <ExamFilePicker label="Bài làm" tone="cover-violet" files={answer} onChange={setAnswer} disabled={!!busy} />
              </>
            ) : (
              <ExamFilePicker label="Ảnh có cả đề và bài làm" tone="cover-violet" files={combined} onChange={setCombined} disabled={!!busy} />
            )}
            <ExamFilePicker label="Đáp án hoặc barem chính thức" tone="cover-amber" files={official} onChange={setOfficial} optional disabled={!!busy} />
            <Button
              type="submit" className="w-full"
              disabled={!!busy || (mode === "separate" ? !exam.length || !answer.length : !combined.length)}
            >
              <Sparkles aria-hidden /> {busy === "grade" ? "Đang tải bài lên…" : "Nhận diện và chấm bài"}
            </Button>
          </form>
          <p className="meta mt-2">PDF, PNG hoặc JPEG. Tối đa 8 MB mỗi tệp và 12 trang, ảnh mỗi lượt.</p>
          {error ? <p role="alert" className="error-box mt-3">{error}</p> : null}
        </section>
        <section className="panel">
          <h2 className="flex items-center gap-2"><History className="size-5" aria-hidden /> Đã chấm</h2>
          {historyError ? <p className="meta" role="status">{historyError}</p> : null}
          {history === null && !historyError ? <p className="meta" role="status">Đang tải lịch sử…</p> : null}
          {history?.length === 0 ? <p className="meta">Chưa có bài thi đã nộp.</p> : null}
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {history?.map((item) => (
              <li key={item.id}>
                <button
                  type="button" disabled={!!busy} aria-pressed={result?.id === item.id}
                  onClick={() => void openSubmission(item.id)}
                  className="row-link aria-pressed:bg-[var(--accent-soft)]"
                >
                  <span className="grow">
                    <span className="title">{new Date(item.created_at + (item.created_at.endsWith("Z") ? "" : "Z")).toLocaleString("vi-VN")}</span>
                    {item.correct_count != null && item.question_count != null ? (
                      <span className="sub2">{item.correct_count}/{item.question_count} câu đúng</span>
                    ) : null}
                  </span>
                  <ExamStatus state={item.state} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      </div>
      <section className="panel" aria-label="Kết quả chấm">
        {result ? (
          <div className="space-y-4">
            {result.state === "needs_review" || result.state === "failed" ? (
              <div>
                <Button type="button" variant="outline" disabled={!!busy} onClick={() => void regrade(result)}>
                  <RefreshCw aria-hidden className={busy === "retry" ? "animate-spin" : undefined} />
                  {busy === "retry" ? "Đang chấm lại…" : "Chấm lại bài đã tải"}
                </Button>
                {retryError ? <p role="alert" className="error-box mt-2">{retryError}</p> : null}
              </div>
            ) : null}
            {result.state === "awaiting_review" ? (
              <ConfirmReadings key={`${result.id}-${result.revision}`} submission={result} mode="review" disabled={!!busy} onUpdated={updated} />
            ) : result.state !== "grading" && !editing && pagesToConfirm(result.analysis.pages, "unsure").length ? (
              <ConfirmReadings key={`${result.id}-${result.revision}`} submission={result} mode="unsure" disabled={!!busy} onUpdated={updated} />
            ) : null}
            <ExamResult result={result} />
            {(result.state === "graded" || result.state === "needs_review") && result.analysis.pages.length ? (
              editing ? (
                <ConfirmReadings
                  key={`${result.id}-${result.revision}-all`} submission={result} mode="edit" disabled={!!busy}
                  onUpdated={updated} onCancel={() => setEditing(false)}
                />
              ) : (
                <Button type="button" variant="outline" disabled={!!busy} onClick={() => setEditing(true)}>
                  <PencilLine aria-hidden /> Sửa bản đọc và chấm lại
                </Button>
              )
            ) : null}
          </div>
        ) : (
          <div className="empty">
            <FileSearch className="mb-2 size-8" aria-hidden />
            <h3>{busy === "grade" ? "Đang xử lý bài thi" : "Chưa có kết quả"}</h3>
            <p>{busy === "grade" ? "AI đang đọc các trang và đối chiếu từng câu." : "Tải đề và bài làm lên hoặc mở một lượt chấm từ lịch sử."}</p>
          </div>
        )}
      </section>
    </div>
  );
}
