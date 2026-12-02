"use client";

import { useEffect, useState } from "react";
import type { Subject } from "@/features/subjects/types";
import { examApi, type MistakesSummary } from "../services/exam-api";
import { PracticeTopic } from "./mistakes-panel";

export const SHOWN_TOPICS = 3;

/** P2 (Hôm nay): the 1–3 topics the learner got wrong most in graded papers,
 * recent mistakes weighing more (G 7.2), each with a quiz to practise it.
 * Nothing is shown before any paper has a mistake. */
export function WeakTopicsCard({ subjects, onOpenAll }: { subjects: Subject[]; onOpenAll: () => void }) {
  const [topics, setTopics] = useState<MistakesSummary["topics"]>([]);

  useEffect(() => {
    let current = true;
    examApi.mistakes().then((data) => { if (current) setTopics(data.topics.slice(0, SHOWN_TOPICS)); })
      .catch(() => {}); // a suggestion only: Hôm nay works without it
    return () => { current = false; };
  }, []);

  if (!topics.length) return null;
  return (
    <section className="dash-block" aria-labelledby="dash-weak-topics">
      <div className="block-head">
        <h2 id="dash-weak-topics" className="block-title">Chủ đề nên ôn</h2>
        <span className="sub">Từ các bài đã chấm</span>
        <button type="button" className="link-btn" onClick={onOpenAll}>Xem tất cả</button>
      </div>
      <ul className="space-y-3" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {topics.map((topic) => (
          <li key={topic.topic} className="space-y-1.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <b>{topic.topic}</b>
              <span className="meta">sai {topic.count} lần</span>
            </div>
            <PracticeTopic topic={topic.topic} subjects={subjects} />
          </li>
        ))}
      </ul>
    </section>
  );
}
