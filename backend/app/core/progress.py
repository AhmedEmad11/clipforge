"""Rate limiter for progress reports. Pure: the clock is injected."""

import time
from collections.abc import Callable


class ProgressThrottle:
    """Allow a report when enough time passed and progress moved by at least min_delta."""

    def __init__(
        self,
        min_interval_s: float = 1.0,
        min_delta: float = 0.01,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._interval = min_interval_s
        self._delta = min_delta
        self._clock = clock or time.monotonic
        self._last_time: float | None = None
        self._last_value = -1.0

    def should_report(self, value: float) -> bool:
        value = min(1.0, max(0.0, value))
        now = self._clock()
        if self._last_time is not None:
            if now - self._last_time < self._interval:
                return False
            if value - self._last_value < self._delta:
                return False
        self._last_time = now
        self._last_value = value
        return True
