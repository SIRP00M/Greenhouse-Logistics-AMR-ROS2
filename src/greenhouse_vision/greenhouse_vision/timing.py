"""Small bounded-memory timing statistics for control loops and diagnostics."""

import time
from collections import deque


class LoopTimer:
    """Records loop interval and busy time in fixed-size buffers (no unbounded growth).

    usage:  timer.begin() at loop start, timer.end() at loop end.
    """

    def __init__(self, window=200):
        self._intervals = deque(maxlen=window)
        self._busy = deque(maxlen=window)
        self._last_begin = None
        self._begin = None
        self.count = 0

    def begin(self):
        now = time.perf_counter()
        if self._last_begin is not None:
            self._intervals.append(now - self._last_begin)
        self._last_begin = now
        self._begin = now

    def end(self):
        if self._begin is not None:
            self._busy.append(time.perf_counter() - self._begin)
            self.count += 1

    @staticmethod
    def _percentile(values, fraction):
        if not values:
            return 0.0
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]

    def summary_ms(self):
        return {
            "interval_p50_ms": 1000.0 * self._percentile(self._intervals, 0.50),
            "interval_p95_ms": 1000.0 * self._percentile(self._intervals, 0.95),
            "interval_max_ms": 1000.0 * (max(self._intervals) if self._intervals else 0.0),
            "busy_p50_ms": 1000.0 * self._percentile(self._busy, 0.50),
            "busy_p95_ms": 1000.0 * self._percentile(self._busy, 0.95),
            "busy_max_ms": 1000.0 * (max(self._busy) if self._busy else 0.0),
            "iterations": float(self.count),
        }
