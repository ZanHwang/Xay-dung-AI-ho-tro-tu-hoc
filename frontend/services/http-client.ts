import { splitEvents, type StreamEvent } from "./sse";
import { errorMessage, NETWORK_ERROR } from "./api-errors";

/** The backend's API root (".../api"); the one place it is read. */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api";
export const AUTH_TOKEN_KEY = "jarvis.auth.token";

type RequestOptions = Omit<RequestInit, "body"> & {
  body?: unknown;
};

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// --- Token ---------------------------------------------------------------
// Kept in localStorage: every tab shares the session and it survives closing
// the browser (a refresh chain still ends 30 days after signing in - backend).
// Versions before this one kept it per tab in sessionStorage; moveLegacyToken
// carries such a token over once so nobody is signed out by the update.

type KeyStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Move a token left in the per-tab store into the shared one (once). */
export function moveLegacyToken(shared: KeyStore, perTab: KeyStore): void {
  const legacy = perTab.getItem(AUTH_TOKEN_KEY);
  if (legacy === null) return;
  if (shared.getItem(AUTH_TOKEN_KEY) === null) shared.setItem(AUTH_TOKEN_KEY, legacy);
  perTab.removeItem(AUTH_TOKEN_KEY);
}

function stores(): { shared: Storage; perTab: Storage } | null {
  if (typeof window === "undefined") return null;
  try {
    return { shared: window.localStorage, perTab: window.sessionStorage };
  } catch {
    return null; // storage blocked (privacy settings)
  }
}

let legacyChecked = false;

export function setAuthToken(token: string): void {
  const s = stores();
  if (!s) return;
  s.shared.setItem(AUTH_TOKEN_KEY, token);
  s.perTab.removeItem(AUTH_TOKEN_KEY);
}

export function getAuthToken(): string | null {
  const s = stores();
  if (!s) return null;
  if (!legacyChecked) {
    legacyChecked = true;
    moveLegacyToken(s.shared, s.perTab);
  }
  return s.shared.getItem(AUTH_TOKEN_KEY);
}

export function clearAuthToken(): void {
  const s = stores();
  if (!s) return;
  s.shared.removeItem(AUTH_TOKEN_KEY);
  s.perTab.removeItem(AUTH_TOKEN_KEY);
}

export function isAuthenticated(): boolean {
  return getAuthToken() !== null;
}

// --- Losing the session ----------------------------------------------------
// "expired": a request came back 401 - the page stays as it is and the app
// shows a notice with a sign-in button, so nothing being typed is lost.
// "signed-out": another tab signed out (the shared token was removed).

export type SessionLoss = "expired" | "signed-out";
const lossListeners = new Set<(reason: SessionLoss) => void>();

export function onSessionLost(listener: (reason: SessionLoss) => void): () => void {
  lossListeners.add(listener);
  return () => lossListeners.delete(listener);
}

function sessionLost(reason: SessionLoss): void {
  if (lossListeners.size === 0) {
    // No screen is listening (outside the app): go to the sign-in page.
    if (typeof window !== "undefined") window.location.href = "/login";
    return;
  }
  lossListeners.forEach((listener) => listener(reason));
}

/** A request came back 401: the session is over (expired, or the password
 * was changed elsewhere). Also for requests made outside `httpClient` (the
 * upload's XMLHttpRequest, which reports progress). */
export function unauthorized(path: string): void {
  const hadToken = getAuthToken() !== null;
  clearAuthToken();
  if (hadToken && !path.startsWith("/auth/")) sessionLost("expired");
}

// --- Server waking up --------------------------------------------------------
// The free Render server sleeps after 15 minutes idle; the first request then
// waits for it to start (up to about a minute). Until one response has come
// back in this page, a request still waiting after SLOW_AFTER_MS marks the
// server as "waking" so the screen can say so.

const SLOW_AFTER_MS = 5000;
let serverAnswered = false;
let waiting = 0;
const wakeListeners = new Set<() => void>();

function setWaiting(delta: number): void {
  waiting = Math.max(0, waiting + delta);
  wakeListeners.forEach((listener) => listener());
}

/** True while a request has waited over 5 s and the server has not answered yet. */
export function serverWaking(): boolean {
  return waiting > 0 && !serverAnswered;
}

export function onServerWakingChange(listener: () => void): () => void {
  wakeListeners.add(listener);
  return () => wakeListeners.delete(listener);
}

function markAnswered(): void {
  if (serverAnswered) return;
  serverAnswered = true;
  wakeListeners.forEach((listener) => listener());
}

/** Wake the backend early (landing / sign-in pages): /health answers from
 * the process alone, so this costs nothing but starts a sleeping server. */
export function wakeServer(): void {
  if (typeof window === "undefined" || serverAnswered) return;
  const root = API_BASE_URL.replace(/\/api\/?$/, "");
  fetch(`${root}/health`).then(markAnswered, () => undefined);
}

// --- Sliding session -------------------------------------------------------
// Access tokens are short-lived; while the user is actually using the app we
// swap the token for a fresh one (POST /auth/refresh) before it expires, so
// they are only logged out after a long stretch of inactivity - not in the
// middle of a quiz, a chat, or a long read (scrolling and touch count too).
const REFRESH_WHEN_REMAINING_MS = 10 * 60 * 1000;
const ACTIVE_WITHIN_MS = 30 * 60 * 1000;
let refreshing: Promise<void> | null = null;
let lastActivity = Date.now();

function tokenExpiresAt(token: string): number | null {
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return typeof payload.exp === "number" ? payload.exp * 1000 : null;
  } catch {
    return null;
  }
}

function refreshTokenIfNeeded(): void {
  const token = getAuthToken();
  if (!token || refreshing) return;
  const expiresAt = tokenExpiresAt(token);
  if (expiresAt === null) return;
  const remaining = expiresAt - Date.now();
  if (remaining <= 0 || remaining > REFRESH_WHEN_REMAINING_MS) return;
  refreshing = fetch(`${API_BASE_URL}/auth/refresh`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  })
    .then(async (response) => {
      if (!response.ok) return;
      const data = (await response.json()) as { access_token?: string };
      // Only replace the token we refreshed - not one set by a new login meanwhile.
      if (data.access_token && getAuthToken() === token) setAuthToken(data.access_token);
    })
    .catch(() => { /* next activity/request tries again */ })
    .finally(() => { refreshing = null; });
}

if (typeof window !== "undefined") {
  const markActive = () => { lastActivity = Date.now(); };
  for (const type of ["pointerdown", "keydown", "wheel", "touchstart"]) {
    window.addEventListener(type, markActive, { passive: true });
  }
  // Scrolling inside a panel (the reader) does not bubble: listen in capture.
  window.addEventListener("scroll", markActive, { passive: true, capture: true });
  // Back to the tab after a while: renew now if the token is close to expiring.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    markActive();
    refreshTokenIfNeeded();
  });
  window.setInterval(() => {
    if (Date.now() - lastActivity < ACTIVE_WITHIN_MS) refreshTokenIfNeeded();
  }, 60 * 1000);
  // Another tab signed out: follow it.
  window.addEventListener("storage", (event) => {
    if (event.key === AUTH_TOKEN_KEY && event.newValue === null && event.oldValue !== null) {
      sessionLost("signed-out");
    }
  });
}

async function send(path: string, options: RequestOptions = {}): Promise<Response> {
  const token = getAuthToken();
  const { body } = options;
  // FormData and URLSearchParams set their own Content-Type.
  const raw = body instanceof FormData || body instanceof URLSearchParams;
  const headers = new Headers(options.headers);

  if (!raw && body !== undefined && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let slow: ReturnType<typeof setTimeout> | undefined;
  let markedSlow = false;
  if (!serverAnswered) {
    slow = setTimeout(() => { markedSlow = true; setWaiting(1); }, SLOW_AFTER_MS);
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      body: raw ? (body as BodyInit) : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(NETWORK_ERROR, 0);
  } finally {
    clearTimeout(slow);
    if (markedSlow) setWaiting(-1);
  }
  markAnswered();

  if (response.status === 401) unauthorized(path);

  if (!response.ok) {
    let data: unknown = null;
    try {
      data = await response.json();
    } catch {
      // not JSON: use the default message
    }
    throw new ApiError(errorMessage(data), response.status);
  }
  if (!path.startsWith("/auth/")) refreshTokenIfNeeded();
  return response;
}

async function request<T>(path: string, options?: RequestOptions): Promise<T> {
  const response = await send(path, options);
  // Handle 204 No Content
  if (response.status === 204) {
    return {} as T;
  }

  return response.json() as Promise<T>;
}

/**
 * POST, then hand each server-sent event to `onEvent` as it arrives (answers
 * that appear piece by piece). Rejects like the other calls when the server
 * refuses the request; a failure after streaming started arrives as an
 * `error` event instead.
 */
async function stream(path: string, body: unknown, onEvent: (event: StreamEvent) => void): Promise<void> {
  const response = await send(path, { method: "POST", body, headers: { Accept: "text/event-stream" } });
  if (!response.body) throw new ApiError("Trình duyệt không đọc được câu trả lời.", 0);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const { events, rest } = splitEvents(done ? `${buffer}\n\n` : buffer);
    buffer = rest;
    events.forEach(onEvent);
    if (done) break;
  }
}

export const httpClient = {
  stream,
  get: <T>(path: string) => request<T>(path),
  getBlob: async (path: string) => (await send(path)).blob(),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "POST", body }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PUT", body }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body }),
};
