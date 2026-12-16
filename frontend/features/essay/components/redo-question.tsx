"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { MarkdownContent } from "@/features/tutor/components/markdown-content";
import { examApi, type MistakeDone, type QuestionToRedo } from "../services/exam-api";

/** Whether the options picked are exactly the right ones. */
export function isRight(picked: string[], right: string[]): boolean {
  return picked.length === right.length && picked.every((letter) => right.includes(letter));
}

/**
 * One missed question to do again. With options: pick, check against the key
 * kept from the grading (no AI). Written: think, open the solution, say
 * "Tôi đã hiểu". `onDone` tells the list once the server has saved it.
 */
export function RedoQuestion({ question, handedIn, done, onDone }: {
  question: QuestionToRedo;
  handedIn: string;
  done: MistakeDone | null;
  onDone: (done: MistakeDone | null) => void;
}) {
  const [picked, setPicked] = useState<string[]>([]);
  // what is under the question: nothing yet, the checked answer, or the solution opened without answering
  const [shown, setShown] = useState<"none" | "checked" | "solution">("none");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const letters = Object.keys(question.options);
  const choice = letters.length > 0;
  const right = isRight(picked, question.right);

  async function save(next: MistakeDone | null) {
    setSaving(true);
    setError("");
    try {
      await examApi.markMistake(question.id, next);
      onDone(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chưa lưu được. Hãy thử lại.");
    } finally {
      setSaving(false);
    }
  }

  function toggle(letter: string) {
    setPicked((current) => question.several
      ? (current.includes(letter) ? current.filter((item) => item !== letter) : [...current, letter])
      : [letter]);
  }

  function check() {
    setShown("checked");
    if (right) void save("right");
  }

  function again() {
    setPicked([]);
    setError("");
    setShown("none");
  }

  if (done === "skipped") {
    return (
      <article className="q-card flex flex-wrap items-center gap-3">
        <p className="meta grow" role="status">Đã bỏ câu {question.question_id} khỏi danh sách.</p>
        <Button type="button" size="sm" variant="outline" disabled={saving} onClick={() => void save(null)}>Hoàn tác</Button>
        {error ? <p role="alert" className="error-box w-full">{error}</p> : null}
      </article>
    );
  }

  const before = question.blank ? "Lần trước bạn bỏ trống câu này."
    : choice ? `Lần trước bạn chọn ${question.picked.join(", ") || "chưa rõ phương án nào"}.` : "";
  return (
    <article className="q-card" aria-label={`Câu ${question.question_id}`}>
      <div className="q-head">
        <span className="q-num">Câu {question.question_id}</span>
        <span className="meta grow">Bài nộp: {handedIn}</span>
        {done ? <span className="pill pill-green">Đã sửa</span> : null}
      </div>
      <div className="mb-3 font-bold"><MarkdownContent allowImages={false}>{question.prompt}</MarkdownContent></div>

      {choice && shown === "none" ? (
        <fieldset>
          <legend className="sr-only">Phương án của câu {question.question_id}</legend>
          {question.several ? <p className="meta mb-2">Câu này có nhiều phương án đúng.</p> : null}
          {letters.map((letter) => {
            const on = picked.includes(letter);
            return (
              <label key={letter} className={on ? "option chosen" : "option"}>
                <input
                  type={question.several ? "checkbox" : "radio"} name={question.id} checked={on}
                  onChange={() => toggle(letter)} style={{ accentColor: "var(--accent)", marginTop: 6 }}
                />
                <span className="key">{letter}</span>
                <span className="grow"><MarkdownContent inline>{question.options[letter]}</MarkdownContent></span>
              </label>
            );
          })}
        </fieldset>
      ) : null}
      {choice && shown !== "none" ? (
        <ul className="answers">
          {letters.map((letter) => {
            const correct = question.right.includes(letter);
            const mine = shown === "checked" && picked.includes(letter);
            return (
              <li key={letter} className={correct ? "answer right" : mine ? "answer wrong" : "answer"}>
                <span className="key">{letter}</span>
                <span className="grow"><MarkdownContent inline>{question.options[letter]}</MarkdownContent></span>
                {correct ? <span className="answer-note">{mine ? "Bạn chọn đúng" : "Đáp án đúng"}</span>
                  : mine ? <span className="answer-note">Bạn chọn</span> : null}
              </li>
            );
          })}
        </ul>
      ) : null}
      {!choice && question.answer ? (
        <div className="quote mb-3">
          <p className="font-semibold">Bài làm lần trước</p>
          <MarkdownContent allowImages={false}>{question.answer}</MarkdownContent>
        </div>
      ) : null}

      {shown === "checked" ? (
        <p role="status" className="mb-2 font-semibold">
          {right ? "Đúng rồi." : "Chưa đúng. Câu này vẫn ở trong danh sách để bạn làm lại."}
        </p>
      ) : null}
      {shown !== "none" ? (
        <div className="mb-3 space-y-2">
          {before ? <p className="meta">{before}</p> : null}
          {choice || !question.feedback ? null : <MarkdownContent allowImages={false}>{question.feedback}</MarkdownContent>}
          <p className="font-semibold">{choice ? "Vì sao" : "Cần sửa"}</p>
          <MarkdownContent allowImages={false}>{question.solution}</MarkdownContent>
          {question.unsure ? <p className="meta">AI chưa chắc về đáp án câu này. Nếu thấy không đúng, hãy hỏi thầy cô hoặc bỏ câu này.</p> : null}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {shown === "none" && choice ? <Button type="button" size="sm" disabled={!picked.length} onClick={check}>Kiểm tra</Button> : null}
        {shown === "none" ? <button type="button" className="link-btn" onClick={() => setShown("solution")}>Xem lời giải</button> : null}
        {shown !== "none" && choice && !done && !(shown === "checked" && right)
          ? <Button type="button" size="sm" variant="outline" onClick={again}>Làm lại câu này</Button> : null}
        {shown === "checked" && right && !done && error
          ? <Button type="button" size="sm" variant="outline" disabled={saving} onClick={() => void save("right")}>Lưu lại</Button> : null}
        {shown !== "none" && !choice && !done
          ? <Button type="button" size="sm" disabled={saving} onClick={() => void save("understood")}>Tôi đã hiểu</Button> : null}
        {done ? null : (
          <button type="button" className="link-btn ml-auto" disabled={saving} onClick={() => void save("skipped")}>Bỏ câu này</button>
        )}
      </div>
      {error ? <p role="alert" className="error-box mt-2">{error}</p> : null}
    </article>
  );
}
