"""极简事件总线：引擎线程 -> SSE 订阅者。"""
from __future__ import annotations

import queue
import threading
from typing import Any

MAX_QUEUE = 256


class Broker:
    def __init__(self) -> None:
        self._subs: set[queue.Queue] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subs.discard(q)

    def publish(self, type_: str, data: Any) -> None:
        event = {"type": type_, "data": data}
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:  # 订阅者太慢：丢掉最旧的一条，保证实时性
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except queue.Empty:
                    pass