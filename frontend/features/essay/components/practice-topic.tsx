"use client";

import { createContext, useContext, useState } from "react";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { quizApi } from "@/features/quiz/services/quiz-api";
import type { Quiz } from "@/features/quiz/types";
import type { Subject } from "@/features/subjects/types";

/** Opens a quiz just made, ready to do, over the page (given by EssayPage). */
export const OpenQuiz = createContext<(quiz: Quiz) => void>(() => {});

/** "Luyện thêm bằng quiz mới": a quiz on the topic, from the documents of the subject the learner picks (a paper has none of its own). */
export function PracticeTopic({ topic, subjects }: { topic: string; subjects: Subject[] }) {
  const openQuiz = useContext(OpenQuiz);
  const [picking, setPicking] = useState(false);
  const [subjectId, setSubjectId] = useState("");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<Quiz | null>(null);
  const [error, setError] = useState("");
  if (!subjects.length) return null;

  async function practice() {
    setBusy(true);
    setError("");
    try {
      const quiz = await quizApi.createNext({ subject_id: subjectId, topic, num_questions: 5, difficulty: "medium" });
      if (!quiz.questions.length) throw new Error("AI chưa tạo được câu hỏi cho chủ đề này.");
      setPicking(false);
      setMade(quiz);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa tạo được quiz.");
    } finally {
      setBusy(false);
    }
  }

  if (made) {
    const subject = subjects.find((item) => item.id === subjectId);
    return (
      <div className="flex flex-wrap items-center gap-2">
        <p role="status" className="meta">Đã có quiz mới {made.questions.length} câu, lưu trong môn {subject?.name ?? ""}.</p>
        <Button type="button" size="sm" onClick={() => openQuiz(made)}>Làm ngay</Button>
      </div>
    );
  }
  if (!picking) {
    return (
      <button type="button" className="link-btn" onClick={() => setPicking(true)}>Luyện thêm chủ đề này bằng quiz mới</button>
    );
  }
  return (
    <div className="space-y-2">
      <p className="meta">AI soạn 5 câu mới từ tài liệu của môn bạn chọn. Môn chưa có tài liệu thì AI tự soạn theo tên môn và chủ đề.</p>
      <div className="flex flex-wrap items-center gap-2">
        <select
          className="input w-auto text-sm" aria-label={`Môn để luyện ${topic}`} value={subjectId} autoFocus
          disabled={busy} onChange={(event) => setSubjectId(event.currentTarget.value)}
        >
          <option value="" disabled>Chọn môn</option>
          {subjects.map((subject) => <option key={subject.id} value={subject.id}>{subject.name}</option>)}
        </select>
        <Button type="button" size="sm" disabled={busy || !subjectId} onClick={() => void practice()}>
          <Sparkles aria-hidden /> {busy ? "Đang tạo quiz…" : "Tạo quiz"}
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setPicking(false)}>Hủy</Button>
      </div>
      {error ? <p role="alert" className="error-box">{error}</p> : null}
    </div>
  );
}
