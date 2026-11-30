"use client";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createQuizStore } from "../services/quiz-store";
import { calculateMastery } from "../services/quiz-engine";
import { quizApi } from "../services/quiz-api";

/**
 * @param userId Scopes the localStorage key so quiz history doesn't leak
 * between accounts sharing the same browser (see createQuizStore).
 */
export function useQuizzes(userId: string) {
  const store = useMemo(() => createQuizStore(() => window.localStorage, userId), [userId]);
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);

  useEffect(() => {
    store.hydrate();
  }, [store]);

  // Then the server's quizzes and results join what the browser kept.
  useEffect(() => {
    Promise.all([quizApi.listFull(), quizApi.getResults()])
      .then(([quizzesResult, resultsResult]) => store.mergeFromServer(quizzesResult.quizzes, resultsResult.results))
      .catch((err: unknown) => console.error("Failed to load quizzes:", err));
  }, [store]);

  const mastery = useMemo(() => calculateMastery(state.quizzes, state.attempts), [state.quizzes, state.attempts]);

  return { ...state, store, mastery };
}

export type QuizController = ReturnType<typeof useQuizzes>;
