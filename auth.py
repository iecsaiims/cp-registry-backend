import os
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

JWT_ALGO = "HS256"
SESSION_HOURS = 8
MAX_FAILS_EMAIL = 5
MAX_FAILS_IP = 20
LOCK_MINUTES = 15
bearer = HTTPBearer(auto_error=False)
_db = None


def init_auth(db):
    global _db
    _db = db


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _pw_bytes(pw):
    # bcrypt only uses the first 72 bytes; bcrypt>=5 raises instead of truncating, so truncate
    # explicitly to keep long passwords working and existing hashes valid.
    return pw.encode()[:72]


def hash_password(pw):
    return bcrypt.hashpw(_pw_bytes(pw), bcrypt.gensalt()).decode()


def verify_password(pw, hashed):
    try:
        return bcrypt.checkpw(_pw_bytes(pw), hashed.encode())
    except ValueError:
        return False


def create_token(user):
    exp = datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)
    payload = {"sub": user["id"], "role": user["role"], "exp": exp, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm=JWT_ALGO), exp.isoformat()


def public_user(u):
    return {k: u.get(k) for k in ("id", "email", "name", "role", "active", "must_change_password", "created_at", "created_by")}


async def too_many_failures(email, ip):
    since = (datetime.now(timezone.utc) - timedelta(minutes=LOCK_MINUTES)).isoformat()
    by_email = await _db.login_attempts.count_documents({"email": email, "ts": {"$gte": since}})
    by_ip = await _db.login_attempts.count_documents({"ip": ip, "ts": {"$gte": since}})
    return by_email >= MAX_FAILS_EMAIL or by_ip >= MAX_FAILS_IP


async def record_failure(email, ip):
    await _db.login_attempts.insert_one({"email": email, "ip": ip, "ts": now_iso()})


async def clear_failures(email):
    await _db.login_attempts.delete_many({"email": email})


async def _load_user(creds: HTTPAuthorizationCredentials):
    if creds is None:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, os.environ["JWT_SECRET"], algorithms=[JWT_ALGO])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Session expired, please log in again")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid session")
    user = await _db.users.find_one({"id": payload["sub"]}, {"_id": 0})
    if not user or not user.get("active", True):
        raise HTTPException(401, "Account disabled or not found")
    return user


async def get_user_any(creds: HTTPAuthorizationCredentials = Depends(bearer)):
    return await _load_user(creds)


async def get_user(creds: HTTPAuthorizationCredentials = Depends(bearer)):
    user = await _load_user(creds)
    if user.get("must_change_password"):
        raise HTTPException(403, "Password change required")
    return user


async def require_faculty(user=Depends(get_user)):
    if user["role"] != "faculty":
        raise HTTPException(403, "Faculty access required")
    return user


def client_ip(request: Request):
    # X-Forwarded-For is applied by uvicorn --proxy-headers, and only from --forwarded-allow-ips,
    # so a client cannot spoof its IP to dodge the per-IP login lockout.
    return request.client.host if request.client else "unknown"
