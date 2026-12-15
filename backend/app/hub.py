"""In-process pub/sub that fans job events out to WebSocket clients, scoped per user."""
from __future__ import annotations

import asyncio
from collections import defaultdict


class Hub:
    def __init__(self):
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, user_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs[user_id].add(q)
        return q

    def unsubscribe(self, user_id: str, q: asyncio.Queue) -> None:
        self._subs[user_id].discard(q)
        if not self._subs[user_id]:
            self._subs.pop(user_id, None)

    def publish(self, user_id: str, message: dict) -> None:
        """Thread-safe: API handlers run in a thread pool, workers run on the loop."""
        if self._loop is None or not self._subs.get(user_id):
            return
        self._loop.call_soon_threadsafe(self._deliver, user_id, message)

    def _deliver(self, user_id: str, message: dict) -> None:
        for q in list(self._subs.get(user_id, ())):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:     # slow consumer: drop instead of growing without bound (back-pressure)
                pass

    def has_subscribers(self, user_id: str) -> bool:
        return bool(self._subs.get(user_id))

    def connection_count(self) -> int:
        return sum(len(s) for s in self._subs.values())
