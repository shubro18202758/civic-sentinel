from __future__ import annotations
import base64, hashlib, hmac, os, secrets, time
import jwt
from fastapi import Depends, HTTPException, Request
from . import config, db

ROLE_RANK = {"viewer": 0, "department_user": 1, "analyst": 2, "municipal_admin": 3, "admin": 4}

def _secret() -> str:
    if config.JWT_SECRET: return config.JWT_SECRET
    p = config.VAR_DIR / "jwt.secret"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True); p.write_text(secrets.token_hex(32)); p.chmod(0o600)
    return p.read_text().strip()

def hash_password(pw: str) -> str:
    salt = os.urandom(16); dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()

def verify_password(pw: str, stored: str) -> bool:
    try:
        s, d = stored.split("$"); salt = base64.b64decode(s)
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000), base64.b64decode(d))
    except Exception:  # noqa: BLE001
        return False

def make_token(username: str, role: str, department: str | None) -> str:
    return jwt.encode({"sub": username, "role": role, "dept": department, "exp": int(time.time()) + config.JWT_TTL_S}, _secret(), algorithm="HS256")

async def current_user(request: Request) -> dict:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "): raise HTTPException(401, "missing bearer token")
    try:
        p = jwt.decode(auth[7:], _secret(), algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}")
    u = await db.fetchrow("SELECT username, role, department, disabled FROM users WHERE username=$1", p["sub"])
    if not u or u["disabled"]: raise HTTPException(401, "user disabled")
    return {"username": u["username"], "role": u["role"], "department": u["department"]}

def require(min_role: str):
    async def dep(user: dict = Depends(current_user)) -> dict:
        if ROLE_RANK.get(user["role"], -1) < ROLE_RANK[min_role]:
            raise HTTPException(403, f"requires role {min_role} or higher")
        return user
    return dep

DEMO_USERS = [("admin", "admin123", "admin", None), ("analyst", "analyst123", "analyst", None), ("muni", "muni123", "municipal_admin", None),
              ("dept_roads", "dept123", "department_user", "Roads & Buildings"), ("viewer", "viewer123", "viewer", None)]

async def ensure_demo_users() -> None:
    for u, pw, role, dept in DEMO_USERS:
        await db.execute("INSERT INTO users(username,password_hash,role,department) VALUES ($1,$2,$3,$4) ON CONFLICT (username) DO NOTHING", u, hash_password(pw), role, dept)
