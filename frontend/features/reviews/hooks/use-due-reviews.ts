"use client";

import { useEffect, useSyncExternalStore } from "react";
import { reviewStore } from "@/features/reviews/services/review-store";

export function useDueReviews() {
  const snapshot = useSyncExternalStore(reviewStore.subscribe, reviewStore.getSnapshot, reviewStore.getSnapshot);

  useEffect(() => {
    void reviewStore.ensureLoaded();
  }, []);

  return { total: snapshot.total, quizzes: snapshot.quizzes };
}
