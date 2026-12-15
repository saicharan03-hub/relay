"""Job handlers. A handler is a plain function: (validated payload, JobContext) -> JSON-serialisable result.

Adding a new job type is one decorated function; the API, the validation, the UI form and the worker pick it up
automatically from the registry.
"""
from __future__ import annotations

import hashlib
import ipaddress
import math
import random
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


class JobCancelled(Exception):
    pass


class JobContext:
    """Passed to every handler so long-running work can stop cooperatively."""

    def __init__(self):
        self._stop = threading.Event()
        self.attempt = 1

    def stop(self) -> None:
        self._stop.set()

    def check(self) -> None:
        if self._stop.is_set():
            raise JobCancelled("stopped by cancel request or timeout")

    def sleep(self, seconds: float) -> None:
        if self._stop.wait(seconds):
            raise JobCancelled("stopped by cancel request or timeout")


@dataclass
class HandlerSpec:
    name: str
    title: str
    description: str
    model: type[BaseModel]
    fn: Callable
    fields: list[dict]


REGISTRY: dict[str, HandlerSpec] = {}


def job_type(name: str, title: str, description: str, model: type[BaseModel], fields: list[dict]):
    def deco(fn):
        REGISTRY[name] = HandlerSpec(name, title, description, model, fn, fields)
        return fn
    return deco


# --------------------------------------------------------------------------------------------- sleep
class SleepIn(BaseModel):
    seconds: float = Field(2, ge=0, le=15)


@job_type("sleep", "Sleep", "Waits for a number of seconds. Good for watching concurrency and queue depth.", SleepIn,
          [{"name": "seconds", "label": "Seconds", "type": "number", "default": 2, "min": 0, "max": 15}])
def run_sleep(p: SleepIn, ctx: JobContext):
    ctx.sleep(p.seconds)
    return {"slept": p.seconds}


# --------------------------------------------------------------------------------------------- noop
class NoopIn(BaseModel):
    pass


@job_type("noop", "No-op", "Finishes immediately. Used by the load test to measure the queue itself, not the work.", NoopIn, [])
def run_noop(p: NoopIn, ctx: JobContext):
    return {"ok": True}


# ------------------------------------------------------------------------------------------ prime_count
class PrimeIn(BaseModel):
    limit: int = Field(500_000, ge=2, le=3_000_000)


@job_type("prime_count", "Prime sieve", "Counts primes up to a limit with the Sieve of Eratosthenes (CPU work).", PrimeIn,
          [{"name": "limit", "label": "Count primes up to", "type": "number", "default": 500000, "min": 2, "max": 3000000}])
def run_primes(p: PrimeIn, ctx: JobContext):
    sieve = bytearray([1]) * (p.limit + 1)
    sieve[0:2] = b"\x00\x00"
    for i in range(2, math.isqrt(p.limit) + 1):
        if i % 64 == 0:
            ctx.check()
        if sieve[i]:
            sieve[i * i::i] = bytes(len(range(i * i, p.limit + 1, i)))
    primes = sieve.count(1)
    return {"limit": p.limit, "primes": primes, "largest": max(i for i in range(p.limit, 1, -1) if sieve[i])}


# ------------------------------------------------------------------------------------------- hash_pow
class PowIn(BaseModel):
    difficulty: int = Field(4, ge=1, le=6)
    data: str = Field("relay", max_length=200)


@job_type("hash_pow", "Proof of work", "Finds a nonce whose SHA-256 starts with N zero hex digits (like mining).", PowIn,
          [{"name": "difficulty", "label": "Leading zeros", "type": "number", "default": 4, "min": 1, "max": 6},
           {"name": "data", "label": "Data", "type": "text", "default": "relay"}])
def run_pow(p: PowIn, ctx: JobContext):
    prefix, nonce = "0" * p.difficulty, 0
    while True:
        if nonce % 2000 == 0:
            ctx.check()
        digest = hashlib.sha256(f"{p.data}{nonce}".encode()).hexdigest()
        if digest.startswith(prefix):
            return {"nonce": nonce, "hash": digest}
        nonce += 1


# ------------------------------------------------------------------------------------------ word_stats
class WordIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=20_000)


@job_type("word_stats", "Word statistics", "Counts words, unique words and the most common ones in a text.", WordIn,
          [{"name": "text", "label": "Text", "type": "textarea", "default": "the quick brown fox jumps over the lazy dog the end"}])
def run_words(p: WordIn, ctx: JobContext):
    words = [w.strip(".,;:!?\"'()").lower() for w in p.text.split()]
    words = [w for w in words if w]
    top = Counter(words).most_common(5)
    return {"words": len(words), "unique": len(set(words)), "top": [{"word": w, "count": c} for w, c in top]}


# ------------------------------------------------------------------------------------------- http_check
class HttpIn(BaseModel):
    url: str = Field(..., max_length=500)

    @field_validator("url")
    @classmethod
    def _scheme(cls, v: str) -> str:
        if urlparse(v).scheme not in ("http", "https"):
            raise ValueError("url must start with http:// or https://")
        return v


@job_type("http_check", "HTTP health check", "Fetches a URL and reports status and latency. Private networks are blocked (SSRF guard).", HttpIn,
          [{"name": "url", "label": "URL", "type": "text", "default": "https://example.com"}])
def run_http(p: HttpIn, ctx: JobContext):
    assert_public_url(p.url)
    t0 = time.perf_counter()
    req = urllib.request.Request(p.url, headers={"User-Agent": "Relay/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read(65536)
            status = resp.status
    except urllib.error.HTTPError as e:
        status, body = e.code, b""
    return {"url": p.url, "status": status, "ok": 200 <= status < 400, "bytes": len(body),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}


def assert_public_url(url: str) -> None:
    """SSRF guard: refuse loopback, private, link-local and reserved addresses (a classic security question)."""
    host = urlparse(url).hostname
    if not host:
        raise ValueError("invalid url")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise ValueError(f"cannot resolve host: {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"blocked address {ip}: private networks are not allowed")


# -------------------------------------------------------------------------------------------- flaky
class FlakyIn(BaseModel):
    fail_rate: float = Field(0.6, ge=0, le=1)
    work_seconds: float = Field(0.5, ge=0, le=5)


@job_type("flaky", "Flaky task", "Fails randomly, so you can watch retries, backoff and the dead-letter queue.", FlakyIn,
          [{"name": "fail_rate", "label": "Failure chance (0 to 1)", "type": "number", "default": 0.6, "min": 0, "max": 1, "step": 0.1},
           {"name": "work_seconds", "label": "Work seconds", "type": "number", "default": 0.5, "min": 0, "max": 5, "step": 0.1}])
def run_flaky(p: FlakyIn, ctx: JobContext):
    ctx.sleep(p.work_seconds)
    if random.random() < p.fail_rate:
        raise RuntimeError("simulated transient failure")
    return {"attempts_needed": ctx.attempt}


def validate_payload(job_type_name: str, payload: dict) -> dict:
    """Validate against the handler's pydantic model and return the normalised payload."""
    spec = REGISTRY.get(job_type_name)
    if spec is None:
        raise KeyError(job_type_name)
    return spec.model(**payload).model_dump()


def catalog() -> list[dict]:
    return [{"name": s.name, "title": s.title, "description": s.description, "fields": s.fields} for s in REGISTRY.values()]
