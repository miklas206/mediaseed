"""Measure server-side file reads without changing the encoder or hash streams."""
import os
import time
from pathlib import Path


class FileProgress:
    """Poll a child's open input. Missing counters never change the media result."""

    def __init__(self, path, report, stage):
        self.path = Path(path)
        self.report = report
        self.stage = stage
        self.next_sample = 0
        self.fd = None
        self.last = None
        self.changed = time.time()

    def sample(self, child):
        now = time.monotonic()
        if not self.report or now < self.next_sample:
            return
        self.next_sample = now + 3
        try:
            source = self.path.stat()
            if source.st_size <= 0:
                return
            proc = Path('/proc') / str(child.pid)
            if self.fd is None:
                for entry in (proc / 'fd').iterdir():
                    try:
                        if os.path.samestat(entry.stat(), source):
                            self.fd = entry
                            break
                    except OSError:
                        continue
            if self.fd is None:
                return
            info = (proc / 'fdinfo' / self.fd.name).read_text()
            position = int(next(line.split()[1] for line in info.splitlines() if line.startswith('pos:')))
            if not os.path.samestat(self.fd.stat(), source):
                self.fd = None
                return
            if not 0 <= position <= source.st_size:
                return
        except (OSError, ValueError, StopIteration, IndexError, AttributeError):
            return
        if self.last != position:
            self.changed = time.time()
            self.last = position
        self.report(self.stage, position, source.st_size, self.changed)
