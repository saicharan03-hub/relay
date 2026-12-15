"""Cross-process signalling on PostgreSQL (LISTEN / NOTIFY).

With one process, the in-memory Hub and an asyncio.Event are enough. Once API and worker processes are separate
(or there are several workers), two things must cross process boundaries:

  * "a job changed"  -> so the API process that holds the WebSocket can push it to the browser
  * "work arrived"   -> so idle workers wake up immediately instead of waiting for the next poll

Both ride on NOTIFY. The payload carries only ids (NOTIFY payloads are capped at 8000 bytes); the receiver reads
the row itself. Each message also carries the sender's instance id so a process ignores its own echoes.

The sender is a background thread fed by a queue, so publishing never blocks the event loop on a database call.
NOTIFY is delivery-best-effort by design: if a message is missed, the polling fallback and the browser's
reconnect-and-reload logic still converge to the right state.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
from typing import Callable

from sqlalchemy import text

log = logging.getLogger("relay.bridge")
EVENTS, WAKE = "relay_events", "relay_wake"


def to_psycopg_dsn(url: str) -> str:
    """SQLAlchemy URL (postgresql+psycopg://...) -> libpq URL (postgresql://...)."""
    scheme, _, rest = url.partition("://")
    return f"{scheme.split('+')[0]}://{rest}"


class PgBridge:
    def __init__(self, url: str, engine, instance: str,
                 on_event: Callable[[str, str], None], on_wake: Callable[[], None]):
        self.dsn, self.engine, self.instance = to_psycopg_dsn(url), engine, instance
        self.on_event, self.on_wake = on_event, on_wake
        self._out: queue.Queue = queue.Queue(maxsize=10_000)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for target, name in ((self._listen, "relay-listen"), (self._send, "relay-notify")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()

    # -------------------------------------------------------------------- sending
    def send_event(self, user_id: str, job_id: str) -> None:
        self._put(EVENTS, {"o": self.instance, "u": user_id, "j": job_id})

    def send_wake(self) -> None:
        self._put(WAKE, {"o": self.instance})

    def _put(self, channel: str, body: dict) -> None:
        try:
            self._out.put_nowait((channel, json.dumps(body)))
        except queue.Full:
            pass                                                 # dropping a notification is safe: see module docstring

    def _send(self) -> None:
        while not self._stop.is_set():
            try:
                channel, body = self._out.get(timeout=0.5)
            except queue.Empty:
                continue
            batch = [(channel, body)]
            while len(batch) < 100:                              # coalesce bursts into one transaction
                try:
                    batch.append(self._out.get_nowait())
                except queue.Empty:
                    break
            try:
                with self.engine.begin() as conn:
                    for c, b in batch:
                        conn.execute(text("SELECT pg_notify(:c, :b)"), {"c": c, "b": b})
            except Exception:
                log.exception("could not send notifications")

    # -------------------------------------------------------------------- receiving
    def _listen(self) -> None:
        import psycopg                                           # imported lazily: only needed on PostgreSQL

        while not self._stop.is_set():
            try:
                with psycopg.connect(self.dsn, autocommit=True) as conn:
                    conn.execute(f"LISTEN {EVENTS}")
                    conn.execute(f"LISTEN {WAKE}")
                    log.info("listening for notifications")
                    for note in conn.notifies(timeout=1.0, stop_after=None):
                        self._handle(note.channel, note.payload)
                        if self._stop.is_set():
                            return
                    # notifies() returns when the timeout passes with nothing to read: loop and check the stop flag
            except Exception:
                if self._stop.is_set():
                    return
                log.exception("listener lost its connection; retrying in 2s")
                self._stop.wait(2.0)

    def _handle(self, channel: str, payload: str) -> None:
        try:
            body = json.loads(payload)
            if body.get("o") == self.instance:
                return
            if channel == WAKE:
                self.on_wake()
            elif channel == EVENTS:
                self.on_event(body["u"], body["j"])
        except Exception:
            log.exception("bad notification: %r", payload[:200])


def make_bridge(settings, engine, pool):
    """A bridge for PostgreSQL deployments; None for SQLite (one process, nothing to signal)."""
    if not settings.database_url.startswith("postgres"):
        return None
    bridge = PgBridge(settings.database_url, engine, pool.instance, pool.publish_remote, pool.wake_local)
    pool.bridge = bridge
    return bridge
