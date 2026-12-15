"""python -m app.worker  ->  a worker-only process (no HTTP). Run several next to an API started with RELAY_START_WORKERS=0.

Needs PostgreSQL: SQLite files cannot be shared safely by several processes. Events reach the API processes (and
their WebSocket clients) through NOTIFY, see bridge.py.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from .bridge import make_bridge
from .config import Settings
from .db import create_schema, make_engine, make_session_factory
from .engine import WorkerPool
from .hub import Hub

log = logging.getLogger("relay.worker")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not settings.database_url.startswith("postgres"):
        raise SystemExit("worker processes need PostgreSQL (set RELAY_DATABASE_URL=postgresql+psycopg://...)")
    engine = make_engine(settings.database_url)
    create_schema(engine)
    pool = WorkerPool(settings, make_session_factory(engine), Hub())
    bridge = make_bridge(settings, engine, pool)
    bridge.start()
    await pool.start()
    log.info("worker process %s running with %d workers", pool.instance, settings.workers)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:                      # Windows: Ctrl+C raises KeyboardInterrupt instead
            pass
    try:
        await stop.wait()
    finally:
        await pool.stop()
        bridge.stop()
        engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
