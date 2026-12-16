"""Authentication, sessions, CSRF and role checks."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Employee, SessionToken, User

COOKIE = "beosztas_session"
ITERATIONS = int(os.environ.get("PBKDF2_ITERATIONS", "310000"))
ROLE_LABELS = {"admin": "Adminisztrátor", "manager": "Vezető", "staff": "Dolgozó"}

DB = Annotated[Session, Depends(get_db, scope="function")]


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str, salt: str | None = None, iterations: int | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    iterations = iterations or ITERATIONS
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations).hex()
    return salt, f"{iterations}${dk}"


def verify_password(password: str, salt: str, stored: str) -> bool:
    iterations, _, dk = stored.partition("$")
    if not dk:  # legacy format without iteration prefix
        iterations, dk = "310000", stored
    _, candidate = hash_password(password, salt, int(iterations))
    return hmac.compare_digest(candidate.partition("$")[2], dk)


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


@dataclass
class CurrentUser:
    id: int
    username: str
    role: str
    employee_id: int | None
    name: str | None
    csrf: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_manager(self) -> bool:
        return self.role in ("admin", "manager")

    def public(self) -> dict:
        return {"id": self.id, "username": self.username, "role": self.role, "role_label": ROLE_LABELS[self.role],
                "employee_id": self.employee_id, "name": self.name, "csrf": self.csrf}


def fail(code: int, message: str):
    raise HTTPException(code, message)


def create_session(db: Session, user: User) -> tuple[str, str]:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    db.execute(delete(SessionToken).where(SessionToken.expires <= now()))
    db.add(SessionToken(token_hash=digest(token), user_id=user.id, csrf=csrf, expires=now() + timedelta(hours=settings.session_hours)))
    return token, csrf


def revoke_sessions(db: Session, *, user_id: int | None = None, employee_id: int | None = None) -> int:
    """Invalidate sessions of a user or of every account linked to an employee."""
    if employee_id is not None:
        ids = db.scalars(select(User.id).where(User.employee_id == employee_id)).all()
    else:
        ids = [user_id]
    if not ids:
        return 0
    return db.execute(delete(SessionToken).where(SessionToken.user_id.in_(ids))).rowcount or 0


def current_user(request: Request, db: DB) -> CurrentUser:
    token = request.cookies.get(COOKIE, "")
    if not token:
        fail(401, "Bejelentkezés szükséges.")
    row = db.execute(
        select(SessionToken, User, Employee)
        .join(User, User.id == SessionToken.user_id)
        .outerjoin(Employee, Employee.id == User.employee_id)
        .where(SessionToken.token_hash == digest(token), SessionToken.expires > now())
    ).first()
    if not row:
        fail(401, "Lejárt munkamenet.")
    sess, user, emp = row
    # Active status is re-checked on every request: deactivation locks the account out immediately.
    if not user.active or (emp is not None and not emp.active):
        db.delete(sess)
        db.commit()
        fail(401, "A fiók inaktív.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), sess.csrf):
            fail(403, "Érvénytelen kérés (CSRF).")
    return CurrentUser(user.id, user.username, user.role, user.employee_id, emp.name if emp else user.username, sess.csrf)


def require_manager(u: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    if not u.is_manager:
        fail(403, "Vezetői jogosultság szükséges.")
    return u


def require_admin(u: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    if not u.is_admin:
        fail(403, "Adminisztrátori jogosultság szükséges.")
    return u


Auth = Annotated[CurrentUser, Depends(current_user)]
Manager = Annotated[CurrentUser, Depends(require_manager)]
Admin = Annotated[CurrentUser, Depends(require_admin)]
