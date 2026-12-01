import { useEffect, useRef } from "react";
import { examApi, type Submission } from "./exam-api";

/** How often a submission still being graded is asked about again. */
export const GRADING_POLL_MS = 3000;

/**
 * While `submission` is being graded in the background (state "grading"),
 * ask the server again every few seconds and hand over the new version once
 * grading has ended (graded, needs_review or failed). Network errors are
 * ignored: the next round tries again.
 */
export function useGradingWatch(submission: Submission | null, onDone: (next: Submission) => void) {
  const id = submission?.state === "grading" ? submission.id : null;
  // The latest onDone, without restarting the timer (and its wait) each render.
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  });
  useEffect(() => {
    if (!id) return;
    let active = true;
    const timer = window.setInterval(() => {
      examApi.submission(id).then((next) => {
        if (active && next.state !== "grading") done.current(next);
      }).catch(() => {});
    }, GRADING_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [id]);
}
