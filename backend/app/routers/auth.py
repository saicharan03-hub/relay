from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from ..deps import current_user, get_db
from ..models import User
from ..schemas import Credentials
from ..security import create_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _token_response(request: Request, user: User) -> dict:
    s = request.app.state.settings
    return {"token": create_token(user.id, s.secret_key, s.token_ttl_minutes),
            "user": {"id": user.id, "email": user.email}}


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, db=Depends(get_db)):
    email = body.email.strip().lower()
    if db.execute(select(User).where(User.email == email)).scalar():
        raise HTTPException(409, "an account with this email already exists")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return _token_response(request, user)


@router.post("/login")
def login(body: Credentials, request: Request, db=Depends(get_db)):
    user = db.execute(select(User).where(User.email == body.email.strip().lower())).scalar()
    # same message for "no such user" and "wrong password": do not reveal which emails exist
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "incorrect email or password")
    return _token_response(request, user)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email}
