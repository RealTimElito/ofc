"""Bounded group commit. Every caller waits for its durable audit transaction."""

import queue
import threading
import time
from concurrent.futures import Future

from sqlalchemy.orm import Session

from app.models import AuditEvent


class AuditWriter:
    def __init__(self, engine):
        self.engine = engine
        self.pending = queue.Queue(maxsize=256)
        self.thread = threading.Thread(target=self._run, name="ofc-audit", daemon=True)
        self.thread.start()

    def write(self, values):
        completion = Future()
        self.pending.put((values, completion), timeout=15)
        # Never acknowledge or silently drop a record before commit succeeds.
        completion.result()

    def close(self):
        self.pending.put(None)
        self.thread.join()

    def _run(self):
        while True:
            first = self.pending.get()
            if first is None:
                return
            batch = [first]
            deadline = time.monotonic() + 0.005
            closing = False
            while len(batch) < 64:
                try:
                    item = self.pending.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if item is None:
                    closing = True
                    break
                batch.append(item)
            try:
                with Session(self.engine) as db:
                    db.add_all(AuditEvent(**values) for values, _ in batch)
                    db.commit()
            except Exception as exc:
                for _, completion in batch:
                    completion.set_exception(exc)
            else:
                for _, completion in batch:
                    completion.set_result(None)
            if closing:
                return
