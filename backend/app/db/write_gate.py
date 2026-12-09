"""FIFO admission to one process's SQLite writers; SQLite still arbitrates processes."""

import threading
from collections import deque


class WriteGate:
    def __init__(self):
        self.condition = threading.Condition()
        self.waiters = deque()
        self.held = False

    def acquire(self):
        ticket = object()
        with self.condition:
            self.waiters.append(ticket)
            try:
                if not self.condition.wait_for(
                    lambda: not self.held and self.waiters[0] is ticket, timeout=15
                ):
                    raise TimeoutError("Database write admission timed out")
                self.held = True
            finally:
                self.waiters.remove(ticket)
                self.condition.notify_all()

    def release(self):
        with self.condition:
            self.held = False
            self.condition.notify_all()
