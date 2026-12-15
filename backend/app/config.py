"""Runtime configuration. Everything is overridable with environment variables (12-factor style)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from dataclasses import dataclass, field


def _env(name: str, default, cast=str):
    raw = os.environ.get(name)
    return default if raw is None else cast(raw)


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./relay.db"
    secret_key: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    token_ttl_minutes: int = 12 * 60

    # worker pool
    workers: int = 4                   # concurrent jobs
    poll_interval: float = 1.0         # fallback poll when no wake-up signal arrives
    job_timeout: float = 30.0          # hard limit for one attempt
    heartbeat_interval: float = 2.0    # running jobs prove they are alive
    visibility_timeout: float = 15.0   # no heartbeat for this long => the worker is presumed dead
    backoff_base: float = 1.0          # retry delay = random(0, min(cap, base * 2^(attempt-1)))
    backoff_cap: float = 30.0
    scheduler_interval: float = 1.0    # how often recurring schedules are checked

    # rate limiting (token bucket, per user, on job submission)
    rate_capacity: int = 40
    rate_refill_per_sec: float = 10.0

    cors_origins: tuple = ("http://localhost:5173", "http://127.0.0.1:5173")
    static_dir: str = ""               # built frontend, served by the API when present
    start_workers: bool = True

    @staticmethod
    def _persistent_secret() -> str:
        """Without RELAY_SECRET_KEY, create one once and reuse it so logins survive a restart."""
        f = Path(".relay-secret")
        try:
            if f.exists():
                return f.read_text().strip()
            key = secrets.token_urlsafe(48)
            f.write_text(key)
            return key
        except OSError:
            return secrets.token_urlsafe(48)

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        origins = _env("RELAY_CORS", ",".join(d.cors_origins))
        return cls(
            database_url=_env("RELAY_DATABASE_URL", d.database_url),
            secret_key=os.environ.get("RELAY_SECRET_KEY") or cls._persistent_secret(),
            token_ttl_minutes=_env("RELAY_TOKEN_TTL_MINUTES", d.token_ttl_minutes, int),
            workers=_env("RELAY_WORKERS", d.workers, int),
            poll_interval=_env("RELAY_POLL_INTERVAL", d.poll_interval, float),
            job_timeout=_env("RELAY_JOB_TIMEOUT", d.job_timeout, float),
            heartbeat_interval=_env("RELAY_HEARTBEAT_INTERVAL", d.heartbeat_interval, float),
            visibility_timeout=_env("RELAY_VISIBILITY_TIMEOUT", d.visibility_timeout, float),
            backoff_base=_env("RELAY_BACKOFF_BASE", d.backoff_base, float),
            backoff_cap=_env("RELAY_BACKOFF_CAP", d.backoff_cap, float),
            scheduler_interval=_env("RELAY_SCHEDULER_INTERVAL", d.scheduler_interval, float),
            start_workers=_env("RELAY_START_WORKERS", "1") not in ("0", "false", "no"),
            rate_capacity=_env("RELAY_RATE_CAPACITY", d.rate_capacity, int),
            rate_refill_per_sec=_env("RELAY_RATE_REFILL", d.rate_refill_per_sec, float),
            cors_origins=tuple(x.strip() for x in origins.split(",") if x.strip()),
            static_dir=_env("RELAY_STATIC_DIR", d.static_dir),
        )
