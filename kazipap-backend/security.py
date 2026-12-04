"""Password hashing, JWT issuing/validation, role guards and rate limiting."""

import base64
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

from db import get_user, reader, transaction, utcnow, iso

SECRET_KEY = os.environ.get("KAZIPAP_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("KAZIPAP_SECRET_KEY is not configured.")

ALGORITHM = "HS256"
JWT_ISSUER = "kazipap-backend"
JWT_AUDIENCE = "kazipap-api"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("KAZIPAP_TOKEN_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.environ.get("KAZIPAP_REFRESH_DAYS", "30"))
STAFF_ROLES = ("staff", "founder")
PASSWORD_MIN_LENGTH = 8

password_hash = PasswordHash.recommended()
security = HTTPBearer(auto_error=False)

# In-memory stores (single-worker suitable)
_attempts = defaultdict(deque)
_login_failures = defaultdict(deque)


def validate_password(password, minimum=PASSWORD_MIN_LENGTH):
    if password is None:
        return
    if len(password) < minimum:
        raise HTTPException(
            status_code=422,
            detail=f"Password must be at least {minimum} characters.",
        )
    if len(password) > 128:
        raise HTTPException(status_code=422, detail="Password is too long.")


def hash_password(password):
    return password_hash.hash(password)


def verify_password(password, hashed):
    if not hashed:
        return False
    try:
        return password_hash.verify(password, hashed)
    except Exception:
        return False


def create_access_token(user):
    now = utcnow()
    payload = {
        "sub": str(user["id"]),
        "role": user["role"],
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        "ver": user.get("token_version", 0),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
):
    unauthorized = HTTPException(
        status_code=401,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or not credentials.credentials:
        raise unauthorized

    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "sub", "role", "iss", "aud", "ver"]},
        )
        user_id = int(payload["sub"])
        token_role = payload["role"]
        token_version = int(payload["ver"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        raise unauthorized

    with reader() as conn:
        user = get_user(conn, user_id)

    if (
        user is None
        or not user["is_active"]
        or user["role"] != token_role
        or user["token_version"] != token_version
    ):
        raise HTTPException(
            status_code=401,
            detail="User account is invalid or the session has ended.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def require_roles(*allowed):
    def dependency(user=Depends(get_current_user)):
        if user["role"] not in allowed:
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to perform this action.",
            )
        return user

    return dependency


require_staff = require_roles(*STAFF_ROLES)
require_founder = require_roles("founder")
require_worker = require_roles("worker")
require_employer = require_roles("employer")

_attempts = defaultdict(deque)


def rate_limit(request: Request, bucket, limit, window=60):
    """Apply the shared Redis-backed limiter, with an in-process fallback."""
    client = request.client.host if request.client else "unknown"
    from rate_limiter import get_rate_limiter

    allowed, remaining, reset_time = get_rate_limiter().check_limit(client, bucket, limit, window)
    request.state.rate_limit_remaining = remaining
    request.state.rate_limit_reset = reset_time
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, reset_time - int(time.time())))},
        )


def revoke_tokens(conn, user_id):
    conn.execute(
        "UPDATE users SET token_version = token_version + 1 WHERE id = ?", (user_id,)
    )


def _hash_token(token: str) -> str:
    """Hash a token for storage."""
    import hashlib
    return hashlib.sha256(token.encode()).hexdigest()


def create_refresh_token(conn, user_id: int) -> str:
    """Create a new refresh token and store its hash."""
    token = secrets.token_urlsafe(48)
    token_hash = _hash_token(token)
    expires_at = utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    conn.execute(
        """INSERT INTO refresh_tokens (user_id, token_hash, expires_at, created_at)
           VALUES (?, ?, ?, ?)""",
        (user_id, token_hash, iso(expires_at), iso()),
    )
    return token


def verify_refresh_token(conn, token: str):
    """Verify a refresh token and return user_id if valid."""
    token_hash = _hash_token(token)
    row = conn.execute(
        """SELECT user_id FROM refresh_tokens
           WHERE token_hash = ? AND revoked = 0 AND expires_at > ?""",
        (token_hash, iso()),
    ).fetchone()
    if not row:
        return None
    return row["user_id"]


def rotate_refresh_token(conn, old_token: str) -> str | None:
    """Revoke old token and create a new one. Returns new token or None if invalid."""
    token_hash = _hash_token(old_token)
    row = conn.execute(
        """SELECT id, user_id FROM refresh_tokens
           WHERE token_hash = ? AND revoked = 0 AND expires_at > ?""",
        (token_hash, iso()),
    ).fetchone()
    if not row:
        return None
    # Revoke old token
    conn.execute(
        "UPDATE refresh_tokens SET revoked = 1, replaced_by = ? WHERE id = ?",
        (None, row["id"]),
    )
    # Create new token
    return create_refresh_token(conn, row["user_id"])


def revoke_all_refresh_tokens(conn, user_id: int):
    """Revoke all refresh tokens for a user."""
    conn.execute(
        "UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ? AND revoked = 0",
        (user_id,),
    )


def revoke_refresh_token_by_id(conn, token_id: int, user_id: int):
    """Revoke a specific refresh token by ID."""
    conn.execute(
        "UPDATE refresh_tokens SET revoked = 1 WHERE id = ? AND user_id = ?",
        (token_id, user_id),
    )


def list_refresh_tokens(conn, user_id: int):
    """List active refresh tokens for a user."""
    rows = conn.execute(
        """SELECT id, created_at, expires_at FROM refresh_tokens
           WHERE user_id = ? AND revoked = 0 AND expires_at > ?
           ORDER BY created_at DESC""",
        (user_id, iso()),
    ).fetchall()
    return [dict(row) for row in rows]


# Failed login attempt tracking
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_MINUTES = 15


def record_login_attempt(conn, identifier: str, ip: str | None, success: bool):
    """Record a login attempt."""
    conn.execute(
        """INSERT INTO login_attempts (identifier, ip, success, attempted_at)
           VALUES (?, ?, ?, ?)""",
        (identifier, ip, 1 if success else 0, iso()),
    )


def check_login_lockout(identifier: str, ip: str | None) -> tuple[bool, int]:
    """Check if identifier/IP is locked out. Returns (is_locked, remaining_minutes)."""
    from datetime import datetime, timezone

    cutoff = utcnow() - timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
    with reader() as conn:
        # Count recent failures for this identifier
        failures = conn.execute(
            """SELECT COUNT(*) FROM login_attempts
               WHERE identifier = ? AND success = 0 AND attempted_at > ?""",
            (identifier, iso(cutoff)),
        ).fetchone()[0]

        # Also check IP-based failures
        ip_failures = 0
        if ip:
            ip_failures = conn.execute(
                """SELECT COUNT(*) FROM login_attempts
                   WHERE ip = ? AND success = 0 AND attempted_at > ?""",
                (ip, iso(cutoff)),
            ).fetchone()[0]

    total_failures = max(failures, ip_failures)
    if total_failures >= MAX_LOGIN_ATTEMPTS:
        # Calculate remaining lockout time
        with reader() as conn:
            last_failure = conn.execute(
                """SELECT attempted_at FROM login_attempts
                   WHERE (identifier = ? OR ip = ?) AND success = 0
                   ORDER BY attempted_at DESC LIMIT 1""",
                (identifier, ip or ""),
            ).fetchone()
        if last_failure:
            try:
                last_time = datetime.fromisoformat(last_failure["attempted_at"].replace("Z", "+00:00"))
                if last_time.tzinfo is None:
                    last_time = last_time.replace(tzinfo=timezone.utc)
                unlock_time = last_time + timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
                now = datetime.now(timezone.utc)
                remaining = max(0, int((unlock_time - now).total_seconds() / 60))
                return True, remaining
            except Exception:
                pass
        return True, LOGIN_LOCKOUT_MINUTES
    return False, 0


def reset_rate_limits():
    _attempts.clear()
    _login_failures.clear()
    from rate_limiter import get_rate_limiter

    get_rate_limiter()._local_fallback.clear()


# TOTP (2FA) support
def generate_totp_secret() -> str:
    """Generate a new TOTP secret."""
    import base64
    return base64.b32encode(secrets.token_bytes(20)).decode()


def verify_totp(secret: str, token: str, window: int = 1) -> bool:
    """Verify a TOTP token."""
    import hmac
    import hashlib
    import time

    try:
        key = base64.b32decode(secret.upper())
    except Exception:
        return False

    counter = int(time.time()) // 30
    for offset in range(-window, window + 1):
        c = counter + offset
        c_bytes = c.to_bytes(8, "big")
        hmac_hash = hmac.new(key, c_bytes, hashlib.sha1).digest()
        offset_val = hmac_hash[-1] & 0x0F
        code = ((hmac_hash[offset_val] & 0x7F) << 24 |
                (hmac_hash[offset_val + 1] & 0xFF) << 16 |
                (hmac_hash[offset_val + 2] & 0xFF) << 8 |
                (hmac_hash[offset_val + 3] & 0xFF)) % 1000000
        if f"{code:06d}" == token:
            return True
    return False


def store_totp_secret(conn, user_id: int, secret: str):
    """Store or update a user's TOTP secret."""
    conn.execute(
        """INSERT INTO totp_secrets (user_id, secret, verified, created_at)
           VALUES (?, ?, 0, ?)
           ON CONFLICT(user_id) DO UPDATE SET secret = excluded.secret, verified = 0""",
        (user_id, secret, iso()),
    )


def get_totp_secret(conn, user_id: int) -> str | None:
    """Get a user's TOTP secret."""
    row = conn.execute(
        "SELECT secret, verified FROM totp_secrets WHERE user_id = ?", (user_id,)
    ).fetchone()
    if not row:
        return None
    return row["secret"]


def verify_totp_for_user(conn, user_id: int, token: str) -> bool:
    """Verify a TOTP token for a user."""
    secret = get_totp_secret(conn, user_id)
    if not secret:
        return False
    return verify_totp(secret, token)


def mark_totp_verified(conn, user_id: int):
    """Mark a user's TOTP as verified."""
    conn.execute(
        "UPDATE totp_secrets SET verified = 1 WHERE user_id = ?", (user_id,)
    )


def is_totp_verified(conn, user_id: int) -> bool:
    """Check if a user has verified TOTP."""
    row = conn.execute(
        "SELECT verified FROM totp_secrets WHERE user_id = ?", (user_id,)
    ).fetchone()
    return bool(row and row["verified"])


def remove_totp_secret(conn, user_id: int):
    """Remove a user's TOTP secret."""
    conn.execute("DELETE FROM totp_secrets WHERE user_id = ?", (user_id,))
