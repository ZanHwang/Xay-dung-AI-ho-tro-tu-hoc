"use client";

import { useEffect, useState } from "react";
import { ListChecks } from "lucide-react";
import { subjectApi } from "@/features/subjects/services/subject-api";
import type { Subject } from "@/features/subjects/types";
import { MathText } from "@/features/tutor/components/math-text";
import { examApi, type MistakeDone, type QuestionsToRedo } from "../services/exam-api";
import { when } from "../services/paper-time";
import { PracticeTopic } from "./practice-topic";
import { RedoQuestion } from "./redo-question";

const TOPICS_SHOWN = 5;

/** "Câu cần làm lại": the questions missed in graded papers, by topic, each
 * to be done again here until none is left. */
export function MistakesPanel() {
  const [todo, setTodo] = useState<QuestionsToRedo | null>(null);
  // What was done since the list was loaded: those questions stay in view, with their solution.
  const [done, setDone] = useState<Record<string, MistakeDone | null>>({});
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [error, setError] = useState("");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let current = true;
    examApi.mistakes().then((data) => { if (current) setTodo(data); })
      .catch((err: unknown) => { if (current) setError(err instanceof Error ? err.message : "Chưa tải được các câu cần làm lại."); });
    subjectApi.list().then((items) => { if (current) setSubjects(items); }).catch(() => {});
    return () => { current = false; };
  }, []);

  if (error) return <p role="alert" className="error-box">{error}</p>;
  if (!todo) return <p role="status" className="meta">Đang tải…</p>;
  const handled = Object.values(done).filter((value) => value !== null);
  const left = todo.left - handled.length;
  const fixed = todo.fixed + handled.filter((value) => value !== "skipped").length;
  if (!todo.topics.length) {
    return (
      <div className="empty">
        <ListChecks className="mb-2 size-8" aria-hidden />
        <h3>{fixed ? "Không còn câu nào cần làm lại" : "Chưa có câu nào cần làm lại"}</h3>
        <p>{fixed ? `Bạn đã sửa được ${fixed} câu. ` : ""}Câu nào bạn làm sai hoặc chưa đủ ý trong bài được chấm sẽ hiện ở đây để bạn làm lại.</p>
      </div>
    );
  }
  const topics = showAll ? todo.topics : todo.topics.slice(0, TOPICS_SHOWN);
  return (
    <div className="redo-list">
      <div className="flex flex-wrap items-baseline justify-between gap-2" role="status">
        <h2>{left ? `Bạn còn ${left} câu cần làm lại` : "Bạn đã làm hết các câu cần làm lại"}</h2>
        {fixed ? <span className="pill pill-green">Đã sửa {fixed} câu</span> : null}
      </div>
      <p className="meta">Đây là các câu bạn làm sai hoặc chưa đủ ý. Làm đúng thì câu đó ra khỏi danh sách.</p>
      {topics.map(({ topic, questions }) => {
        const remaining = questions.filter((question) => !done[question.id]).length;
        return (
          <section key={topic} className="space-y-3" aria-label={topic}>
            <div className="flex flex-wrap items-baseline gap-x-3">
              <h3><MathText>{topic}</MathText></h3>
              <span className="meta">{remaining ? `còn ${remaining} câu` : "đã xong"}</span>
            </div>
            {questions.map((question) => (
              <RedoQuestion
                key={question.id} question={question} handedIn={when(question.handed_in_at)} done={done[question.id] ?? null}
                onDone={(value) => setDone((current) => ({ ...current, [question.id]: value }))}
              />
            ))}
            <PracticeTopic topic={topic} subjects={subjects} />
          </section>
        );
      })}
      {todo.topics.length > topics.length ? (
        <button type="button" className="link-btn" onClick={() => setShowAll(true)}>
          Xem thêm {todo.topics.length - topics.length} chủ đề
        </button>
      ) : null}
    </div>
  );
}
