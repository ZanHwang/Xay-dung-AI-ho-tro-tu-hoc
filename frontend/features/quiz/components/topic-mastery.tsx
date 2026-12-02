"use client";

import { useEffect, useState } from "react";
import { quizApi, type TopicMastery as Mastery } from "../services/quiz-api";

/**
 * "Mức nắm chủ đề" (H10): for each topic of the subject, the chance the
 * learner still recalls its quiz questions now, from the forgetting model
 * (half-life regression over their own answers). Weakest first.
 */
export function TopicMastery({ subjectId, refreshKey = 0 }: { subjectId: string; refreshKey?: number }) {
  const [items, setItems] = useState<Mastery[] | null>(null);
  useEffect(() => {
    let current = true;
    quizApi.mastery(subjectId).then((data) => { if (current) setItems(data); }).catch(() => { if (current) setItems([]); });
    return () => { current = false; };
  }, [subjectId, refreshKey]);
  if (!items?.length) return null;
  return (
    <section aria-label="Mức nắm chủ đề" className="mb-4">
      <div className="block-head"><h2 className="block-title">Mức nắm chủ đề</h2></div>
      <p className="meta mb-2">Ước lượng khả năng bạn còn nhớ các câu của từng chủ đề lúc này (mô hình quên, theo lịch sử làm quiz).</p>
      <ul className="space-y-2" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {items.map((item) => {
          const percent = Math.round(item.mastery * 100);
          const tone = percent >= 80 ? "var(--ok, #16a34a)" : percent >= 50 ? "var(--warn, #d97706)" : "var(--bad, #dc2626)";
          return (
            <li key={item.topic}>
              <div className="flex justify-between gap-2 text-sm">
                <span>{item.topic}</span>
                <span className="meta">{percent}% · {item.questions} câu{item.due ? ` · ${item.due} câu đến hạn ôn` : ""}</span>
              </div>
              <div className="h-2 rounded-full bg-muted" role="meter" aria-label={item.topic} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                <div className="h-2 rounded-full" style={{ width: `${percent}%`, background: tone }} />
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
