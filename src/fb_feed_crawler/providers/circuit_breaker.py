"""Per-provider circuit breaker: closed -> open -> half_open."""
from __future__ import annotations

import time

from ..config import settings


class CircuitBreaker:
    """
    Three states:
      - closed:     requests flow normally
      - open:       too many failures; requests skipped for `cooldown` seconds
      - half_open:  after cooldown, one trial request is allowed

    Thread/coroutine-safe enough for single-process async (GIL + single loop).
    """

    def __init__(
        self,
        fail_threshold: int | None = None,
        cooldown_sec: float | None = None,
    ) -> None:
        self.fail_threshold = fail_threshold or settings.cb_fail_threshold
        self.cooldown = cooldown_sec or settings.cb_cooldown_sec
        self.failures = 0
        self.state = "closed"
        self.opened_at = 0.0

    def allow(self) -> bool:
        if self.state == "open":
            if time.time() - self.opened_at > self.cooldown:
                self.state = "half_open"
                return True
            return False
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.state = "closed"

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.fail_threshold:
            self.state = "open"
            self.opened_at = time.time()

    def snapshot(self) -> dict:
        return {"state": self.state, "failures": self.failures}
