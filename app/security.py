"""Tokens, hashing and a tiny in-memory rate limiter."""
import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque


def new_token(nbytes: int = 18) -> str:
    """URL-safe random secret. 18 bytes = 144 bits, impossible to guess."""
    return secrets.token_urlsafe(nbytes)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def salted(value: str | None, salt: str) -> str | None:
    if not value:
        return None
    return sha256(f"{salt}:{value}")[:32]


class RateLimiter:
    """Sliding-window limiter keyed by (bucket, client). Good enough for one process."""

    def __init__(self):
        self._hits: dict[tuple, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, bucket: str, key: str, limit: int, window_s: int) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[(bucket, key)]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self):
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
