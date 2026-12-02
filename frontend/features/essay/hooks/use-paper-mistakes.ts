"use client";

import { useEffect, useState } from "react";
import { examApi, type PaperMistake, type Submission } from "../services/exam-api";

/** How often to ask again while a paper's mistakes are still being tagged
 * (G 7.1: the result shows first), and for how long at most. */
export const POLL_MS = 3000;
export const MAX_POLLS = 20;

/** P1: a graded paper's mistakes by question id; empty until they are known. */
export function usePaperMistakes(result: Submission): Map<string, PaperMistake> {
  // kept with the grading they belong to: another paper / a regrade shows none until loaded
  const [loaded, setLoaded] = useState<{ key: string; items: PaperMistake[] }>({ key: "", items: [] });
  const missed = result.analysis.grades.some((grade) => Number(grade.points) < Number(grade.max_points));
  const active = result.state === "graded" && missed;
  const key = `${result.id}:${result.revision}`;

  useEffect(() => {
    if (!active) return;
    let current = true;
    let polls = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = () => {
      examApi.paperMistakes(result.id).then((data) => {
        if (!current) return;
        // an older server may answer something else: then there is no hint
        const items = Array.isArray(data?.items) ? data.items : [];
        setLoaded({ key, items });
        if (data?.ready === false && ++polls < MAX_POLLS) timer = setTimeout(load, POLL_MS);
      }).catch(() => {}); // only a hint: the result itself is already shown
    };
    load();
    return () => { current = false; if (timer) clearTimeout(timer); };
  }, [active, key, result.id]);

  const items = active && loaded.key === key ? loaded.items : [];
  return new Map(items.map((item) => [item.question_id, item]));
}
