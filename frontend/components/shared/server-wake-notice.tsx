"use client";

import { useEffect, useSyncExternalStore } from "react";
import { onServerWakingChange, serverWaking, wakeServer } from "@/services/http-client";

/** Starts a sleeping backend as soon as the page opens (landing, sign-in),
 * so it is up by the time the user has typed their password. */
export function WakeServer() {
  useEffect(() => wakeServer(), []);
  return null;
}

/** "The server is starting" - shown while a request has waited over 5 s
 * and the (sleeping, free-plan) server has not answered yet. */
export function ServerWakeNotice() {
  const waking = useSyncExternalStore(onServerWakingChange, serverWaking, () => false);
  if (!waking) return null;
  return (
    <p role="status" className="sub2" style={{ textAlign: "center" }}>
      Máy chủ đang khởi động, có thể mất tới 1 phút…
    </p>
  );
}
