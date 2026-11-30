"use client";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createQuizStore } from "../services/quiz-store";
import { calculateMastery } from "../services/quiz-engine";
import { quizApi } from "../services/quiz-api";

/**
 * @param userId Scopes the localStorage key so quiz history doesn't leak
 * between accounts sharing the same browser (see createQuizStore).
 */
const SYNC_OVERLAP_MS = 10 * 60 * 1000;

export function useQuizzes(userId: string) {
  const store = useMemo(() => createQuizStore(() => window.localStorage, userId), [userId]);
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);

  useEffect(() => {
    store.hydrate();
  }, [store]);

  // Then the server's quizzes and results join what the browser kept - only
  // what came after the last download (all of it the first time, or after
  // signing out). Ten minutes of overlap cover a quiz saved while the last
  // download ran; what is already here is skipped.
  useEffect(() => {
    const last = store.getSnapshot().syncedAt;
    const since = last ? new Date(Date.parse(last) - SYNC_OVERLAP_MS).toISOString() : undefined;
    Promise.all([quizApi.listFull(since), quizApi.getResults(undefined, { since })])
      .then(([quizzesResult, resultsResult]) => {
        store.mergeFromServer(quizzesResult.quizzes, resultsResult.results);
        store.markSynced(quizzesResult.syncedAt, quizzesResult.quizIds);
      })
      .catch((err: unknown) => console.error("Failed to load quizzes:", err));
  }, [store]);

  const mastery = useMemo(() => calculateMastery(state.quizzes, state.attempts), [state.quizzes, state.attempts]);

  return { ...state, store, mastery };
}

export type QuizController = ReturnType<typeof useQuizzes>;
