"""Application factory. `create_app(settings)` builds an isolated app, which is what makes the tests simple."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Settings
from .bridge import make_bridge
from .db import create_schema, make_engine, make_session_factory
from .engine import WorkerPool
from .hub import Hub
from .ratelimit import RateLimiter
from .routers import auth, jobs, schedules
from .security import decode_token
from .models import User

log = logging.getLogger("relay")
DEFAULT_STATIC = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.database_url)
    create_schema(engine)
    session_factory = make_session_factory(engine)
    hub = Hub()
    pool = WorkerPool(settings, session_factory, hub)
    bridge = make_bridge(settings, engine, pool)          # PostgreSQL only: cross-process events and wake-ups

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.bind_loop(asyncio.get_running_loop())
        if bridge:
            bridge.start()
        if settings.start_workers:
            await pool.start()
        yield
        await pool.stop()
        if bridge:
            bridge.stop()
        engine.dispose()

    app = FastAPI(title="Relay", version=__version__, lifespan=lifespan,
                  description="Real-time job queue and observability platform")
    app.state.settings, app.state.session_factory, app.state.hub, app.state.pool = settings, session_factory, hub, pool
    app.state.limiter = RateLimiter(settings.rate_capacity, settings.rate_refill_per_sec)

    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["*"],
                       allow_headers=["*"], expose_headers=["Retry-After", "Idempotent-Replay", "X-Request-Time-ms"])

    @app.middleware("http")
    async def timing_and_security_headers(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-Time-ms"] = f"{(time.perf_counter() - t0) * 1000:.1f}"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    app.include_router(auth.router)
    app.include_router(jobs.router)
    app.include_router(schedules.router)

    @app.get("/api/health", tags=["meta"])
    def health():
        return {"status": "ok", "version": __version__, "workers": pool.stats()}

    @app.websocket("/ws")
    async def ws(socket: WebSocket, token: str = ""):
        user_id = decode_token(token, settings.secret_key)
        if user_id is None:
            await socket.close(code=4401)
            return
        exists = await asyncio.to_thread(lambda: _user_exists(session_factory, user_id))
        if not exists:
            await socket.close(code=4401)
            return
        await socket.accept()
        queue = hub.subscribe(user_id)
        await socket.send_json({"type": "hello", "version": __version__})

        async def pump():
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20)
                except asyncio.TimeoutError:
                    msg = {"type": "ping"}                      # keeps proxies from closing an idle socket
                await socket.send_json(msg)

        async def listen():
            while True:
                await socket.receive_text()                      # client pings; also detects disconnects

        tasks = [asyncio.create_task(pump()), asyncio.create_task(listen())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            hub.unsubscribe(user_id, queue)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error", exc_info=exc)
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    _mount_frontend(app, Path(settings.static_dir) if settings.static_dir else DEFAULT_STATIC)
    return app


def _user_exists(session_factory, user_id: str) -> bool:
    with session_factory() as db:
        return db.get(User, user_id) is not None


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built React app from the same origin: one process, one port, no CORS in production."""
    index = dist / "index.html"
    if not index.exists():
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/") or path == "ws":
            return JSONResponse({"detail": "not found"}, status_code=404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:   # no path traversal
            return FileResponse(candidate)
        return FileResponse(index)




def get_app() -> FastAPI:  # `uvicorn app.main:get_app --factory`
    return create_app()
