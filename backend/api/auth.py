from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text

from ..config import settings
from ..models import Employee, SessionToken, User
from ..security import COOKIE, DB, ROLE_LABELS, Auth, create_session, digest, fail, hash_password, revoke_sessions, verify_password
from .common import audit

router = APIRouter(tags=["Hitelesítés"])


class Login(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    old_password: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.get("/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"ok": True, "environment": "demo", "version": "0.2.0"}


@router.post("/login")
def login(data: Login, response: Response, db: DB):
    user = db.scalars(select(User).where(User.username == data.username.strip().lower())).first()
    if not user or not verify_password(data.password, user.salt, user.password):
        fail(401, "Hibás tesztfiók vagy jelszó.")
    emp = db.get(Employee, user.employee_id) if user.employee_id else None
    if not user.active or (emp is not None and not emp.active):
        fail(403, "A fiók inaktív, a bejelentkezés nem engedélyezett.")
    token, csrf = create_session(db, user)
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=settings.session_hours * 3600, secure=settings.cookie_secure)
    return {"id": user.id, "username": user.username, "role": user.role, "role_label": ROLE_LABELS[user.role],
            "employee_id": user.employee_id, "name": emp.name if emp else user.username, "csrf": csrf}


@router.get("/session")
def session(u: Auth):
    return u.public()


@router.post("/logout")
def logout(request: Request, response: Response, u: Auth, db: DB):
    db.execute(delete(SessionToken).where(SessionToken.token_hash == digest(request.cookies.get(COOKIE, ""))))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.post("/password")
def change_password(data: PasswordChange, u: Auth, db: DB, request: Request):
    user = db.get(User, u.id)
    if not verify_password(data.old_password, user.salt, user.password):
        fail(422, "A jelenlegi jelszó hibás.")
    user.salt, user.password = hash_password(data.new_password)
    # keep the current session, drop every other one
    current = digest(request.cookies.get(COOKIE, ""))
    db.execute(delete(SessionToken).where(SessionToken.user_id == user.id, SessionToken.token_hash != current))
    audit(db, u, "user.password", user.username, "user")
    return {"ok": True}


__all__ = ["router", "revoke_sessions"]
