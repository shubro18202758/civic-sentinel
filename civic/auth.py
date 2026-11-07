"""Passwords, JWT sessions, per-permission authorisation and login throttling. Enforced on the server for every route."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

import jwt
from fastapi import Depends, HTTPException, Request

from . import config, db

ROLE_RANK = {"viewer": 0, "department_user": 1, "analyst": 2, "municipal_admin": 3, "admin": 4}

# Least privilege, spelled out. PRD 4.1: a viewer reads dashboards and reports but not source records; a department user reads
# their own department's evidence; analysts review; municipal administrators read across departments and configure alerts;
# system administrators manage users, sources and retention.
PERMISSIONS: dict[str, set[str]] = {
    "dashboards": {"viewer", "department_user", "analyst", "municipal_admin", "admin"},
    "reports.read": {"viewer", "department_user", "analyst", "municipal_admin", "admin"},
    "records.read": {"department_user", "analyst", "municipal_admin", "admin"},
    "export": {"department_user", "analyst", "municipal_admin", "admin"},
    "review": {"analyst", "admin"},
    "annotate": {"analyst", "admin"},
    "alerts.triage": {"analyst", "municipal_admin", "admin"},
    "alerts.configure": {"municipal_admin", "admin"},
    "reports.generate": {"analyst", "municipal_admin", "admin"},
    "summaries.generate": {"analyst", "municipal_admin", "admin"},
    "evaluation.read": {"analyst", "municipal_admin", "admin"},
    "audit.read": {"municipal_admin", "admin"},
    "kpis.read": {"municipal_admin", "admin"},
    "admin": {"admin"},
}

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 5
IP_WINDOW_S = 600
IP_MAX_FAILURES = 30
_ip_failures: dict[str, deque] = defaultdict(deque)
_DUMMY_HASH: str | None = None
COMMON_PASSWORDS = {"password", "password1", "12345678", "123456789", "1234567890", "qwerty123", "admin123", "administrator", "rajkot123", "letmein123", "welcome123", "changeme", "changeme123"}


def _secret() -> str:
    if config.JWT_SECRET:
        return config.JWT_SECRET
    p = config.VAR_DIR / "jwt.secret"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_hex(32))
        p.chmod(0o600)
    return p.read_text().strip()


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(pw: str, stored: str) -> bool:
    try:
        s, d = stored.split("$")
        salt = base64.b64decode(s)
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000), base64.b64decode(d))
    except Exception:  # noqa: BLE001
        return False


def password_problem(pw: str, username: str = "") -> str | None:
    """A policy violation as a sentence, or None. Length over composition rules, plus a short deny list."""
    if len(pw) < 10:
        return "Passwords need at least 10 characters."
    if pw.lower() in COMMON_PASSWORDS:
        return "That password is too common."
    if username and username.lower() in pw.lower():
        return "The password must not contain the username."
    return None


def make_token(username: str, role: str, department: str | None) -> str:
    now = int(time.time())
    return jwt.encode({"sub": username, "role": role, "dept": department, "iat": now, "exp": now + config.JWT_TTL_S}, _secret(), algorithm="HS256")


def perms_of(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)


def _ip_blocked(ip: str) -> bool:
    q = _ip_failures[ip]
    cutoff = time.monotonic() - IP_WINDOW_S
    while q and q[0] < cutoff:
        q.popleft()
    if not q:
        del _ip_failures[ip]  # so that the table stays the size of current attacks, not of every address ever seen
        return False
    return len(q) >= IP_MAX_FAILURES


async def authenticate(username: str, password: str, ip: str) -> dict:
    """Verifies a login with per-account lockout and per-address throttling; every outcome is audited."""
    global _DUMMY_HASH
    if _ip_blocked(ip):
        await db.audit(username[:80], "login.throttled", None, {"ip": ip})
        raise HTTPException(429, "Too many failed sign-ins from this address. Try again in a few minutes.")
    u = await db.fetchrow("SELECT * FROM users WHERE username=$1", username)
    if u and u["locked_until"] and u["locked_until"].timestamp() > time.time():
        await db.audit(username, "login.locked", None, {"ip": ip})
        raise HTTPException(429, f"This account is locked for {LOCK_MINUTES} minutes after repeated failed sign-ins.")
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    # An unknown username costs the same as a wrong password, so timing does not reveal which accounts exist.
    ok = verify_password(password, u["password_hash"] if u else _DUMMY_HASH)
    if not u or not ok or u["disabled"]:
        _ip_failures[ip].append(time.monotonic())
        if u and not u["disabled"]:
            failed = (u["failed_logins"] or 0) + 1
            if failed >= MAX_FAILED_LOGINS:
                await db.execute("UPDATE users SET failed_logins=0, locked_until=now() + ($2 || ' minutes')::interval WHERE username=$1", username, str(LOCK_MINUTES))
                await db.audit(username, "login.account_locked", None, {"ip": ip})
            else:
                await db.execute("UPDATE users SET failed_logins=$2 WHERE username=$1", username, failed)
        await db.audit(username[:80], "login.failed", None, {"ip": ip})
        raise HTTPException(401, "invalid credentials")
    await db.execute("UPDATE users SET failed_logins=0, locked_until=NULL, last_login=now() WHERE username=$1", username)
    await db.audit(username, "login.ok", None, {"ip": ip})
    return dict(u)


async def current_user(request: Request) -> dict:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    try:
        p = jwt.decode(auth[7:], _secret(), algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}") from e
    u = await db.fetchrow("SELECT username, role, department, disabled, must_change_password, password_changed_at FROM users WHERE username=$1", p["sub"])
    if not u or u["disabled"]:
        raise HTTPException(401, "user disabled")
    if u["password_changed_at"] and p.get("iat", 0) < int(u["password_changed_at"].timestamp()):
        raise HTTPException(401, "password changed; please sign in again")
    request.state.user = u["username"]
    if u["must_change_password"] and request.url.path not in ("/api/auth/change-password", "/api/me"):
        raise HTTPException(403, "password change required")
    return {"username": u["username"], "role": u["role"], "department": u["department"]}


def require(permission: str):
    if permission not in PERMISSIONS:
        raise ValueError(f"unknown permission {permission}")

    async def dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in PERMISSIONS[permission]:
            raise HTTPException(403, f"your role ({user['role']}) does not include '{permission}'")
        return user

    dep.permission = permission  # read by the API-doc generator
    return dep


DEMO_USERS = [
    ("admin", "admin123", "admin", None),
    ("analyst", "analyst123", "analyst", None),
    ("muni", "muni123", "municipal_admin", None),
    ("dept_roads", "dept123", "department_user", "Roads & Buildings"),
    ("viewer", "viewer123", "viewer", None),
]


async def retire_demo_accounts() -> int:
    """Outside demo mode, any account still using a published demo password is disabled at start. A pilot database promoted to production must not keep admin/admin123."""
    if config.DEMO_USERS:
        return 0
    n = 0
    for username, password, _, _ in DEMO_USERS:
        row = await db.fetchrow("SELECT password_hash FROM users WHERE username=$1 AND NOT disabled", username)
        if row and verify_password(password, row["password_hash"]):
            await db.execute("UPDATE users SET disabled=TRUE WHERE username=$1", username)
            await db.audit("system", "user.demo_account_disabled", username)
            n += 1
    return n


async def ensure_demo_users() -> None:
    """Pilot convenience, off in production. Bootstraps nothing when disabled: see `python -m civic create-admin`."""
    if not config.DEMO_USERS:
        return
    for u, pw, role, dept in DEMO_USERS:
        await db.execute("INSERT INTO users(username,password_hash,role,department) VALUES ($1,$2,$3,$4) ON CONFLICT (username) DO NOTHING", u, hash_password(pw), role, dept)
