from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from passlib.hash import bcrypt

from models import SessionLocal, User, AccessKey
from auth.jwt_auth import get_current_user
from security.access_keys import hash_key
from security.limits import allow_auth_attempt, quota_snapshot, trust_proxy_headers
from security.tokens import create_access_token

router = APIRouter()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _client_ip(request) -> str:
    if trust_proxy_headers():
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _issue(user: User) -> dict:
    return create_access_token(user.username, user.role)


@router.post("/auth/login")
def login(req: dict, request: Request, db: Session = Depends(get_db)):
    """Username and password login, kept for existing harnesses."""
    username = req.get("username")
    password = req.get("password")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Missing credentials")

    allowed, retry = allow_auth_attempt(_client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again shortly.",
            headers={"Retry-After": str(retry)},
        )

    user = db.query(User).filter(User.username == username).first()

    if not user or not bcrypt.verify(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return _issue(user)


@router.post("/auth/key")
def login_with_key(req: dict, request: Request, db: Session = Depends(get_db)):
    """Exchange a revocable tester key for a short-lived JWT."""
    raw_key = (req.get("key") or "").strip()
    if not raw_key or len(raw_key) < 16:
        raise HTTPException(status_code=400, detail="Missing access key")

    allowed, retry = allow_auth_attempt(_client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again shortly.",
            headers={"Retry-After": str(retry)},
        )

    row = (
        db.query(AccessKey)
        .filter(AccessKey.key_hash == hash_key(raw_key), AccessKey.active == True)  # noqa: E712
        .first()
    )
    if not row:
        raise HTTPException(status_code=401, detail="Invalid or revoked access key")

    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or user.role != row.role:
        raise HTTPException(status_code=401, detail="Access key is no longer valid")

    row.last_used_at = datetime.utcnow()
    db.commit()

    payload = _issue(user)
    payload["label"] = row.label
    return payload


@router.get("/auth/me")
def me(actor: User = Depends(get_current_user)):
    return {
        "username": actor.username,
        "role": actor.role,
        "quota": quota_snapshot(actor.username),
    }


@router.get("/quota")
def quota(actor: User = Depends(get_current_user)):
    return quota_snapshot(actor.username)