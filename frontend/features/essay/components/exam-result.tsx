"use client";

import { ScanText } from "lucide-react";
import { MarkdownContent } from "@/features/tutor/components/markdown-content";
import type { ExamKind, Points, Question, Submission, SubmissionSummary } from "../services/exam-api";
import { ExamOriginals, fileRoles } from "./exam-files";
import { usePaperMistakes } from "../hooks/use-paper-mistakes";
import { TopicHint, useSubjects } from "./topic-hint";

const kinds: Record<ExamKind, string> = {
  multiple_choice: "Trắc nghiệm",
  written: "Tự luận",
  mixed: "Đề kết hợp",
};
const sources = { official: "Đáp án chính thức", ai: "Đáp án do AI lập" };

/**
 * What the learner is told instead of a score (owner's choice 02/12/2026):
 * right, wrong, or partly right (written answers missing some points).
 */
export function verdictOf(points: Points, max: Points, partlyLabel = "Đúng một phần") {
  const earned = Number(points);
  const full = Number(max);
  if (earned >= full) return { label: "Đúng", tone: "pill-green", right: true } as const;
  if (earned > 0) return { label: partlyLabel, tone: "pill-amber", right: false } as const;
  return { label: "Sai", tone: "pill-red", right: false } as const;
}

export function ExamStatus({ state }: { state: SubmissionSummary["state"] }) {
  if (state === "grading") return <span className="pill pill-blue">Đang chấm…</span>;
  if (state === "failed") return <span className="pill pill-red">Chưa chấm được</span>;
  if (state === "awaiting_review") return <span className="pill pill-amber">Chờ bạn xem bản đọc</span>;
  if (state === "needs_review") return <span className="pill pill-amber">Cần kiểm tra</span>;
  return <span className="pill pill-blue">Đã chấm AI</span>;
}

export function ExamQuestion({ question }: { question: Question }) {
  return (
    <div className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">Câu {question.id}</span>
      </div>
      <MarkdownContent allowImages={false}>{question.prompt}</MarkdownContent>
      {Object.keys(question.options).length ? (
        <ul className="ml-1 grid gap-x-5 gap-y-1 text-sm sm:grid-cols-2">
          {Object.entries(question.options).map(([letter, option]) => (
            <li key={letter} className="flex items-baseline gap-2">
              <strong>{letter}.</strong><MarkdownContent allowImages={false}>{option}</MarkdownContent>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function ExamResult({ result }: { result: Submission }) {
  const { analysis } = result;
  const gradeById = new Map(analysis.grades.map((grade) => [grade.id, grade]));
  const answerById = new Map(analysis.answers.map((answer) => [answer.id, answer]));
  const reviewById = new Map((analysis.review_items ?? []).map((item) => [item.id, item.reason]));
  const verdicts = analysis.grades.map((grade) => verdictOf(grade.points, grade.max_points));
  const correctCount = verdicts.filter((verdict) => verdict.right).length;
  const partlyCount = verdicts.filter((verdict) => verdict.tone === "pill-amber").length;
  const graded = analysis.grades.length > 0;
  const mistakes = usePaperMistakes(result);
  const subjects = useSubjects([...mistakes.values()].some((item) => item.times >= 2));
  return (
    <div className="space-y-5">
      <div className="total pb-1">
        {graded ? <span className="score-pen big">{correctCount}/{analysis.questions.length}</span> : null}
        <div className="min-w-0 flex-1">
          <h3>{graded ? "câu đúng" : "Chưa chấm"}</h3>
          <p className="meta">
            AI chấm đúng / sai từng câu{result.kind ? `, ${kinds[result.kind].toLowerCase()}` : ""}
          </p>
          {partlyCount ? <p className="meta">{partlyCount} câu đúng một phần</p> : null}
          {reviewById.size ? <p className="meta">{reviewById.size} câu cần bạn kiểm tra</p> : null}
        </div>
        <ExamStatus state={result.state} />
      </div>

      {analysis.reason ? (
        result.state === "failed"
          ? <p role="alert" className="error-box">{analysis.reason}</p>
          : <p role="status" className="banner banner-info">{analysis.reason}</p>
      ) : null}
      {result.state === "grading" ? (
        <p className="meta">Bạn có thể rời trang này: bài vẫn được chấm và kết quả được lưu lại.</p>
      ) : null}
      <ExamOriginals submissionId={result.id} files={result.files} />
      {analysis.pages.length && result.state !== "awaiting_review" ? (
        <details className="rounded-xl border p-3">
          <summary className="cursor-pointer text-sm font-semibold"><ScanText className="mr-2 inline size-4" /> Nội dung nhận diện từ bản gốc</summary>
          <ul className="mt-3 space-y-3">
            {analysis.pages.map((page, index) => (
              <li key={index} className="rounded-lg bg-muted p-3">
                <p className="meta break-all">{fileRoles[page.role]} · {page.file} · Trang {page.page}</p>
                {page.readable ? null : <span className="pill pill-amber mt-1">Chưa đọc rõ</span>}
                {page.text ? <MarkdownContent allowImages={false}>{page.text}</MarkdownContent> : null}
                {page.choices.length ? (
                  <p className="meta mt-2">
                    Dấu chọn {page.choices.map((choice) => `Câu ${choice.label} · ${choice.selected_options.join(", ")}`).join(" / ")}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {analysis.questions.map((question) => {
        const grade = gradeById.get(question.id);
        const answer = answerById.get(question.id);
        const review = reviewById.get(question.id);
        const mistake = mistakes.get(question.id);
        return (
          <article key={question.id} className="graded space-y-3">
            <div className="flex flex-wrap justify-between gap-2">
              <ExamQuestion question={question} />
              <div className="flex flex-wrap items-start gap-1.5">
                {grade ? (() => {
                  const verdict = verdictOf(grade.points, grade.max_points);
                  return <span className={`pill ${verdict.tone}`}>{verdict.label}</span>;
                })() : null}
                {grade?.confidence ? (
                  <span className={`pill ${grade.confidence === "high" ? "pill-grey" : "pill-amber"}`} title={(grade.confidence_notes ?? []).join(" ")}>
                    {grade.confidence === "high" ? "AI chắc chắn" : "Nên xem lại"}
                  </span>
                ) : null}
                {review ? <span className="pill pill-amber">Cần kiểm tra</span> : null}
              </div>
            </div>
            {review ? <p className="meta">{review}</p> : null}
            {answer ? (
              <div className="rounded-lg bg-muted p-3 text-sm">
                <p className="font-medium">Bài làm nhận diện</p>
                {answer.status === "blank" ? <p>Bỏ trống</p> : answer.status === "unreadable" ? <p>Chưa đọc rõ</p> :
                  answer.selected_options.length ? <p>{answer.selected_options.join(", ")}</p> :
                    <MarkdownContent allowImages={false}>{answer.text}</MarkdownContent>}
                {answer.evidence ? <div className="meta mt-2 border-l-2 pl-2"><MarkdownContent allowImages={false}>{answer.evidence}</MarkdownContent></div> : null}
              </div>
            ) : null}
            {grade ? (
              <div className="space-y-2 text-sm">
                <span className="pill pill-grey">{sources[grade.source]}</span>
                {grade.confidence_notes?.length ? (
                  <ul className="meta list-disc pl-5">
                    {grade.confidence_notes.map((note) => <li key={note}>{note}</li>)}
                  </ul>
                ) : null}
                {grade.correct_options.length ? <p><strong>Đáp án:</strong> {grade.correct_options.join(", ")}</p> : null}
                <MarkdownContent allowImages={false}>{grade.feedback}</MarkdownContent>
                {grade.criteria.length ? (
                  <ul className="space-y-2">
                    {grade.criteria.map((criterion, index) => (
                      <li key={index} className="rounded-lg border p-2.5">
                        <div className="flex flex-wrap justify-between gap-1 font-medium">
                          <MarkdownContent allowImages={false}>{criterion.label}</MarkdownContent>
                          {(() => {
                            const verdict = verdictOf(criterion.points, criterion.max_points, "Đạt một phần");
                            return <span className={`pill ${verdict.tone}`}>{verdict.right ? "Đạt" : verdict.tone === "pill-red" ? "Chưa đạt" : verdict.label}</span>;
                          })()}
                        </div>
                        {criterion.quote ? <blockquote className="quote"><span className="mark-hl">{criterion.quote}</span></blockquote> : null}
                        <MarkdownContent allowImages={false}>{criterion.feedback}</MarkdownContent>
                      </li>
                    ))}
                  </ul>
                ) : null}
                <div>
                  <p className="font-semibold">{Number(grade.points) < Number(grade.max_points) ? "Hướng dẫn sửa" : "Lời giải tham khảo"}</p>
                  <MarkdownContent allowImages={false}>{grade.correction}</MarkdownContent>
                </div>
                {mistake ? <TopicHint mistake={mistake} subjects={subjects} /> : null}
              </div>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}
