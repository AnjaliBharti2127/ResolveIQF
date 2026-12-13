import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Depends, Request

from app.auth import Principal, get_principal
from app.config import get_settings
from app.errors import RateLimited


class SlidingWindowLimiter:
    """Per-user write limiter. In-memory, so per instance and reset on restart; the
    authoritative cost control is the per-org daily LLM budget enforced in the agent."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, limit: int, window_s: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                raise RateLimited("Too many requests, please slow down", details={"retry_after_s": int(window_s - (now - q[0])) + 1})
            q.append(now)


limiter = SlidingWindowLimiter()


def rate_limited_principal(request: Request, p: Principal = Depends(get_principal)) -> Principal:
    if request.method in ("POST", "PATCH", "PUT", "DELETE"):
        limiter.check(str(p.user_id), get_settings().rate_limit_per_minute)
    return p
