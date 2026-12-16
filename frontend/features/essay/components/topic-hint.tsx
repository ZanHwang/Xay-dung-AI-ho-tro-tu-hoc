"use client";

import { useEffect, useState } from "react";
import { History } from "lucide-react";
import { subjectApi } from "@/features/subjects/services/subject-api";
import type { Subject } from "@/features/subjects/types";
import { MathText } from "@/features/tutor/components/math-text";
import type { PaperMistake } from "../services/exam-api";
import { PracticeTopic } from "./practice-topic";

/** The learner's subjects, loaded once for the "Tạo quiz luyện" buttons. */
export function useSubjects(enabled: boolean): Subject[] {
  const [subjects, setSubjects] = useState<Subject[]>([]);
  useEffect(() => {
    if (!enabled) return;
    let current = true;
    subjectApi.list().then((items) => { if (current) setSubjects(items); }).catch(() => {});
    return () => { current = false; };
  }, [enabled]);
  return subjects;
}

/** P1: under a wrong answer whose topic went wrong before too. */
export function TopicHint({ mistake, subjects }: { mistake: PaperMistake; subjects: Subject[] }) {
  if (mistake.times < 2) return null;
  return (
    <div className="banner banner-info space-y-2" role="note">
      <div className="flex items-center gap-2 text-sm">
        <History className="size-4 shrink-0" aria-hidden />
        <MathText>{`Bạn đã sai chủ đề “${mistake.topic}” ${mistake.times} lần.`}</MathText>
      </div>
      <PracticeTopic topic={mistake.topic} subjects={subjects} />
    </div>
  );
}
