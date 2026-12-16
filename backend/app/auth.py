"""Registration, password hashing (scrypt), session tokens, login throttling."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Literal, Optional

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .config import settings
from .db import db, future_iso, now_iso

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
Gender = Literal["female", "male", "other", "prefer_not_to_say"]


# ------------------------------------------------------------ request models
class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(max_length=200)
    password: str = Field(min_length=8, max_length=128)
    age: int = Field(ge=0, le=120)
    gender: Gender

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address")
        return v

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str) -> str:
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            raise ValueError("Password must contain at least one letter and one number")
        return v


class LoginIn(BaseModel):
    email: str
    password: str


# ---------------------------------------------------------------- passwords
_N, _R, _P = 2 ** 14, 8, 1


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, h = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


# ------------------------------------------------------------------ sessions
def _hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def create_session(user_id: int, user_agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute(
            "INSERT INTO sessions(token_hash,user_id,expires_at,user_agent) VALUES (?,?,?,?)",
            (_hash_token(token), user_id, future_iso(days=settings.SESSION_DAYS), user_agent[:200]),
        )
    return token


def delete_session(token: str) -> None:
    with db() as c:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (_hash_token(token),))


def user_from_token(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    with db() as c:
        row = c.execute(
            """SELECT u.id,u.name,u.email,u.age,u.gender FROM sessions s
               JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=? AND s.expires_at > ?""",
            (_hash_token(token), now_iso()),
        ).fetchone()
    return dict(row) if row else None


def extract_token(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(settings.COOKIE_NAME)


def current_user(request: Request) -> dict:
    user = user_from_token(extract_token(request))
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return user


CurrentUser = Depends(current_user)


# ----------------------------------------------------------- login throttling
_fails: dict[str, list[float]] = {}  # key -> [count, locked_until]


def check_throttle(key: str) -> None:
    rec = _fails.get(key)
    if rec and rec[1] > time.time():
        wait = int(rec[1] - time.time()) + 1
        raise HTTPException(429, f"Too many failed attempts. Try again in {wait} seconds.")


def record_fail(key: str) -> None:
    rec = _fails.setdefault(key, [0, 0.0])
    rec[0] += 1
    if rec[0] >= settings.MAX_LOGIN_FAILS:
        rec[0], rec[1] = 0, time.time() + settings.LOGIN_LOCK_SECONDS


def clear_fails(key: str) -> None:
    _fails.pop(key, None)


# A real hash to compare against when the email does not exist (keeps timing equal).
_DUMMY = hash_password("not-a-real-password-1")
