"""Small, dependency-free web hardening: security headers and a per-client rate limiter.

* :data:`SECURITY_HEADERS` — a strict Content-Security-Policy (the page has no inline
  scripts or styles), no framing, no MIME sniffing, a tight referrer policy, and camera
  access only for this site (the webcam scan).
* :class:`RateLimiter` — a sliding-window counter per ``(bucket, client)``. It lives in
  process memory, so on a serverless host each warm instance counts separately: it blunts
  bursts and runaway scripts against the paid/free-tier AI endpoints rather than being a
  hard global quota.
"""

from __future__ import annotations

import threading
import time
from collections import deque

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cdn.socket.io",
    "style-src 'self' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: blob: https:",
    "connect-src 'self' ws: wss:",
    "media-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

# (requests, seconds) per client for each protected bucket.
LIMITS: dict[str, tuple[int, int]] = {
    "analyze": (12, 60),     # vision calls (1-4 photos each)
    "agent": (30, 60),       # LLM chat
    "receipt": (20, 60),
    "barcode": (30, 60),
    "cuisine": (60, 60),
    "write": (120, 60),      # general state-changing API calls
}


class RateLimiter:
    """Sliding-window limiter: at most ``limit`` hits per ``window`` seconds per key."""

    def __init__(self, clock=time.monotonic) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def hit(self, bucket: str, client: str, limit: int, window: int) -> int | None:
        """Record a hit. Returns ``None`` if allowed, else seconds until a slot frees up."""
        now = self._clock()
        key = (bucket, client)
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(window - (now - q[0])) + 1)
            q.append(now)
            if len(self._hits) > 10_000:  # bound memory: drop idle keys
                for k in [k for k, v in self._hits.items() if not v][:5_000]:
                    self._hits.pop(k, None)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_id(remote_addr: str | None, forwarded_for: str | None, real_ip: str | None) -> str:
    """Best guess at the caller's IP behind a proxy (Vercel sets these headers)."""
    if real_ip and real_ip.strip():
        return real_ip.strip()[:64]
    if forwarded_for and forwarded_for.strip():
        return forwarded_for.split(",")[0].strip()[:64]
    return (remote_addr or "unknown")[:64]
