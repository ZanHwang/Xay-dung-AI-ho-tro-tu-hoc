"""In-memory limits on signing in and signing up.

Kept in the server's memory: Render runs one instance, and a restart only
forgets the counts (acceptable for these limits). The routes using this are
plain `def` routes run on worker threads, hence the lock.
"""
import math
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request, status

WINDOW_SECONDS = 15 * 60
LOGIN_FAILURES_PER_EMAIL = 10      # wrong passwords before the email is locked
LOCK_SECONDS = 15 * 60
LOGIN_ATTEMPTS_PER_IP = 30         # sign-in attempts per IP per window
SIGNUPS_PER_IP = 10                # new accounts per IP per hour
SIGNUP_WINDOW_SECONDS = 60 * 60
RESET_MAILS_PER_EMAIL = 3          # "forgot password" emails per address per hour
RESET_REQUESTS_PER_IP = 10         # "forgot password" requests per IP per hour
RESET_ATTEMPTS_PER_IP = 20         # new-password attempts (links tried) per IP per window
_MAX_KEYS = 10_000                 # beyond this, expired entries are swept


def client_ip(request: Request) -> str:
    """The caller's address: the first X-Forwarded-For entry (Render's proxy
    puts the browser's address there), else the socket peer."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first
    return request.client.host if request.client else "unknown"


def _too_many(seconds: float) -> HTTPException:
    minutes = max(1, math.ceil(seconds / 60))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Bạn đã thử quá nhiều lần. Thử lại sau {minutes} phút.",
        headers={"Retry-After": str(max(1, math.ceil(seconds)))},
    )


class _Events:
    """Timestamps per key inside a sliding window."""

    def __init__(self, window: float):
        self.window = window
        self.items: Dict[str, Deque[float]] = {}

    def _recent(self, key: str, now: float) -> Deque[float]:
        events = self.items.get(key)
        if events is None:
            return deque()
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            del self.items[key]
        return events

    def count(self, key: str, now: float) -> int:
        return len(self._recent(key, now))

    def wait(self, key: str, now: float) -> float:
        """Seconds until the oldest event in the window expires."""
        events = self._recent(key, now)
        return events[0] + self.window - now if events else 0.0

    def add(self, key: str, now: float) -> None:
        if len(self.items) >= _MAX_KEYS:
            for stale in list(self.items):
                self._recent(stale, now)
        self.items.setdefault(key, deque()).append(now)

    def clear(self, key: str) -> None:
        self.items.pop(key, None)


class AuthLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._ip_attempts = _Events(WINDOW_SECONDS)
        self._failures = _Events(WINDOW_SECONDS)
        self._locked_until: Dict[str, float] = {}
        self._signups = _Events(SIGNUP_WINDOW_SECONDS)
        self._reset_mails = _Events(SIGNUP_WINDOW_SECONDS)
        self._reset_requests = _Events(SIGNUP_WINDOW_SECONDS)
        self._reset_attempts = _Events(WINDOW_SECONDS)

    def before_login(self, ip: str, email: str, now: Optional[float] = None) -> None:
        """Raise 429 when this IP tried too often or this email is locked;
        otherwise count the attempt."""
        now = time.monotonic() if now is None else now
        with self._lock:
            until = self._locked_until.get(email)
            if until is not None:
                if until > now:
                    raise _too_many(until - now)
                del self._locked_until[email]
            if self._ip_attempts.count(ip, now) >= LOGIN_ATTEMPTS_PER_IP:
                raise _too_many(self._ip_attempts.wait(ip, now))
            self._ip_attempts.add(ip, now)

    def login_failed(self, email: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._failures.add(email, now)
            if self._failures.count(email, now) >= LOGIN_FAILURES_PER_EMAIL:
                self._failures.clear(email)
                if len(self._locked_until) >= _MAX_KEYS:
                    self._locked_until = {k: v for k, v in self._locked_until.items() if v > now}
                self._locked_until[email] = now + LOCK_SECONDS

    def login_succeeded(self, email: str) -> None:
        with self._lock:
            self._failures.clear(email)

    def before_signup(self, ip: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._signups.count(ip, now) >= SIGNUPS_PER_IP:
                raise _too_many(self._signups.wait(ip, now))

    def signed_up(self, ip: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._signups.add(ip, now)


    def before_reset_request(self, ip: str, email: str, now: Optional[float] = None) -> bool:
        """429 when this IP asked too often; False (send nothing, answer the
        same) when this email already got its emails this hour."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._reset_requests.count(ip, now) >= RESET_REQUESTS_PER_IP:
                raise _too_many(self._reset_requests.wait(ip, now))
            self._reset_requests.add(ip, now)
            if self._reset_mails.count(email, now) >= RESET_MAILS_PER_EMAIL:
                return False
            self._reset_mails.add(email, now)
            return True

    def before_reset(self, ip: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._reset_attempts.count(ip, now) >= RESET_ATTEMPTS_PER_IP:
                raise _too_many(self._reset_attempts.wait(ip, now))
            self._reset_attempts.add(ip, now)


auth_limiter = AuthLimiter()
