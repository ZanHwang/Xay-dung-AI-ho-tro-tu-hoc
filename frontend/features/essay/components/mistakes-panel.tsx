"use client";

import { useEffect, useState } from "react";
import { ListChecks, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { subjectApi } from "@/features/subjects/services/subject-api";
import type { Subject } from "@/features/subjects/types";
import { MathText } from "@/features/tutor/components/math-text";
import { quizApi } from "@/features/quiz/services/quiz-api";
import { examApi, type MistakesSummary } from "../services/exam-api";

const errorLabels: Record<string, string> = {
  tinh_toan: "Tính toán sai",
  khai_niem: "Hiểu sai kiến thức",
  doc_de: "Đọc sai / hiểu sai đề",
  thieu_buoc: "Thiếu bước, thiếu ý",
  trinh_bay: "Trình bày, diễn đạt",
  khac: "Khác",
};

const TOPICS_SHOWN = 5;

/** "Tạo quiz luyện chủ đề này": a quiz on the topic in the subject the learner picks (a paper has none of its own). */
export function PracticeTopic({ topic, subjects }: { topic: string; subjects: Subject[] }) {
  const [picking, setPicking] = useState(false);
  const [subjectId, setSubjectId] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  if (!subjects.length) return <p className="meta">Tạo một môn học để luyện chủ đề này bằng quiz.</p>;

  async function practice() {
    setBusy(true);
    setError("");
    setDone("");
    try {
      const quiz = await quizApi.createNext({ subject_id: subjectId, topic, num_questions: 5, difficulty: "medium" });
      if (!quiz.questions.length) throw new Error("AI chưa tạo được câu hỏi cho chủ đề này.");
      const subject = subjects.find((item) => item.id === subjectId);
      setPicking(false);
      setDone(`Đã tạo “${quiz.title}” (${quiz.questions.length} câu) trong môn ${subject?.name ?? ""}. Mở môn đó, mục Quiz để làm.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa tạo được quiz.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      {picking ? (
        <>
          <select
            className="input w-auto text-sm" aria-label={`Môn để luyện ${topic}`} value={subjectId} autoFocus
            disabled={busy} onChange={(event) => setSubjectId(event.currentTarget.value)}
          >
            <option value="" disabled>Lưu quiz vào môn nào?</option>
            {subjects.map((subject) => <option key={subject.id} value={subject.id}>{subject.name}</option>)}
          </select>
          <Button type="button" size="sm" disabled={busy || !subjectId} onClick={() => void practice()}>
            <Sparkles aria-hidden /> {busy ? "Đang tạo quiz…" : "Tạo quiz"}
          </Button>
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setPicking(false)}>Hủy</Button>
        </>
      ) : (
        <Button type="button" size="sm" variant="outline" onClick={() => { setDone(""); setPicking(true); }}>
          <Sparkles aria-hidden /> Tạo quiz luyện chủ đề này
        </Button>
      )}
      {done ? <p role="status" className="meta w-full">{done}</p> : null}
      {error ? <p role="alert" className="error-box w-full">{error}</p> : null}
    </div>
  );
}

export function MistakesPanel() {
  const [summary, setSummary] = useState<MistakesSummary | null>(null);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [error, setError] = useState("");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let current = true;
    examApi.mistakes().then((data) => { if (current) setSummary(data); })
      .catch((err: unknown) => { if (current) setError(err instanceof Error ? err.message : "Chưa tải được lỗi hay gặp."); });
    subjectApi.list().then((items) => { if (current) setSubjects(items); }).catch(() => {});
    return () => { current = false; };
  }, []);

  if (error) return <p role="alert" className="error-box">{error}</p>;
  if (!summary) return <p role="status" className="meta">Đang tải…</p>;
  if (!summary.total) {
    return (
      <div className="empty">
        <ListChecks className="mb-2 size-8" aria-hidden />
        <h3>Chưa có lỗi nào được ghi lại</h3>
        <p>Sau mỗi bài được chấm, các câu sai hoặc chưa đủ ý sẽ được xếp theo chủ đề và loại lỗi ở đây.</p>
      </div>
    );
  }
  return (
    <div className="two-col">
      <section className="panel" aria-label="Chủ đề nên ôn">
        <h2>Chủ đề nên ôn</h2>
        <p className="meta mb-3">Xếp theo số câu sai hoặc chưa đủ ý trong các bài bạn đã chấm; lỗi gần đây được tính nặng hơn lỗi cũ. Đề nộp nhiều lần chỉ tính lần mới nhất.</p>
        <ul className="space-y-3" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {(showAll ? summary.topics : summary.topics.slice(0, TOPICS_SHOWN)).map((topic) => (
            <li key={topic.topic} className="graded space-y-2">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <MathText className="font-bold">{topic.topic}</MathText>
                <span className="meta">{topic.count} câu · {topic.papers} bài</span>
              </div>
              {topic.parts?.length ? <MathText className="meta">{`Gồm: ${topic.parts.join(", ")}`}</MathText> : null}
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(topic.error_types).map(([type, count]) => (
                  <span key={type} className="pill pill-amber">{errorLabels[type] ?? type}: {count}</span>
                ))}
              </div>
              <PracticeTopic topic={topic.topic} subjects={subjects} />
            </li>
          ))}
        </ul>
        {!showAll && summary.topics.length > TOPICS_SHOWN ? (
          <button type="button" className="link-btn mt-3" onClick={() => setShowAll(true)}>
            Xem thêm {summary.topics.length - TOPICS_SHOWN} chủ đề
          </button>
        ) : null}
      </section>
      <div className="panel-stack">
        <section className="panel" aria-label="Loại lỗi">
          <h2>Loại lỗi hay gặp</h2>
          <ul className="space-y-1" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {summary.error_types.map((item) => (
              <li key={item.type} className="flex justify-between gap-2"><span>{item.label}</span><b>{item.count}</b></li>
            ))}
          </ul>
        </section>
        <section className="panel" aria-label="Lỗi gần đây">
          <h2>Gần đây</h2>
          <ul className="space-y-2" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {summary.recent.map((item) => (
              <li key={`${item.submission_id}-${item.question_id}`}>
                <div className="flex flex-wrap gap-x-1 text-sm">
                  <b>Câu {item.question_id}</b> · <MathText>{item.topic}</MathText>
                </div>
                <MathText className="meta">{`${errorLabels[item.error_type] ?? item.error_type}${item.summary ? `: ${item.summary}` : ""}`}</MathText>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
