"""Non-blocking CSV logging: ROS callbacks enqueue, a background thread writes.

Guarantees (tested):
  * `submit()` never blocks the caller (control loops must not wait for disk I/O)
  * memory is bounded by `max_rows`; when the writer cannot keep up rows are DROPPED and counted
  * the drop count is exposed so it can be logged as a fault event (data loss is never silent)
"""

import csv
import os
import queue
import threading
import time


class BoundedCsvWriter:

    def __init__(self, directory, max_rows=2000, flush_period_s=1.0):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)

        self._queue = queue.Queue(maxsize=max_rows)
        self._files = {}
        self._writers = {}
        self._stop = threading.Event()
        self._flush_period = flush_period_s

        self.dropped = 0
        self.written = 0
        self.max_depth_seen = 0

        self._thread = threading.Thread(
            target=self._run, name="research-log-writer", daemon=True
        )
        self._thread.start()

    # ------------------------------------------------------------------
    def declare(self, stream, header):
        """Create a stream (CSV file) with a header row. Call before submit()."""
        handle = open(
            os.path.join(self.directory, f"{stream}.csv"),
            "w",
            newline="",
            buffering=1 << 16,
        )
        writer = csv.writer(handle)
        writer.writerow(header)
        self._files[stream] = handle
        self._writers[stream] = writer

    def submit(self, stream, row):
        """Queue one row. Returns False (and counts a drop) if the queue is full."""
        try:
            self._queue.put_nowait((stream, row))
            depth = self._queue.qsize()
            if depth > self.max_depth_seen:
                self.max_depth_seen = depth
            return True
        except queue.Full:
            self.dropped += 1
            return False

    def depth(self):
        return self._queue.qsize()

    # ------------------------------------------------------------------
    def _run(self):
        next_flush = time.monotonic() + self._flush_period

        while not self._stop.is_set() or not self._queue.empty():
            try:
                stream, row = self._queue.get(timeout=0.1)
            except queue.Empty:
                stream = None

            if stream is not None:
                self._writers[stream].writerow(row)
                self.written += 1

            if time.monotonic() >= next_flush:
                for handle in self._files.values():
                    handle.flush()
                next_flush = time.monotonic() + self._flush_period

    def close(self):
        self._stop.set()
        self._thread.join(timeout=5.0)
        for handle in self._files.values():
            handle.flush()
            handle.close()
