"""FastAPI dependencies: database session, current user, rate limiting."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Request

from .models import User
from .security import decode_token


def get_db(request: Request):
    with request.app.state.session_factory() as db:
        yield db


def current_user(request: Request, authorization: str | None = Header(default=None), db=Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    user_id = decode_token(authorization[7:].strip(), request.app.state.settings.secret_key)
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


def rate_limited(request: Request, user: User = Depends(current_user)) -> User:
    ok, wait = request.app.state.limiter.take(user.id)
    if not ok:
        raise HTTPException(429, "rate limit exceeded", headers={"Retry-After": str(max(1, round(wait)))})
    return user
