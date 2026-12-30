import time
from collections import defaultdict, deque
from threading import Lock


class SlidingWindowRateLimiter:
    """Small in-process limiter for the single-instance public demo.

    Multi-instance deployments should also enforce a limit at the reverse proxy
    or use a shared store; this limiter intentionally has no external dependency.
    """

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                return False
            events.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


demo_login_rate_limiter = SlidingWindowRateLimiter()
login_rate_limiter = SlidingWindowRateLimiter()
