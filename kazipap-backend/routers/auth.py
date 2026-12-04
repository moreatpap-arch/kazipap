"""Authentication, one-time codes, refresh tokens, email verification, 2FA and session management."""

import os
import secrets
import sys
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from db import audit, get_user, iso, reader, transaction, utcnow
from schemas import (
    LoginRequest,
    OtpRequest,
    OtpVerify,
    PasswordChange,
    RefreshRequest,
    EmailVerificationRequest,
    EmailVerificationVerify,
    TotpVerify,
)
from security import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    REFRESH_TOKEN_EXPIRE_DAYS,
    create_access_token,
    create_refresh_token,
    verify_refresh_token,
    rotate_refresh_token,
    revoke_all_refresh_tokens,
    revoke_refresh_token_by_id,
    list_refresh_tokens,
    get_current_user,
    hash_password,
    rate_limit,
    revoke_tokens,
    verify_password,
    record_login_attempt,
    check_login_lockout,
    generate_totp_secret,
    verify_totp_for_user,
    store_totp_secret,
    get_totp_secret,
    mark_totp_verified,
    is_totp_verified,
    remove_totp_secret,
)
from services import otp_hash, otp_matches

router = APIRouter()

DEV_MODE = os.environ.get("KAZIPAP_DEV_MODE", "0").lower() in ("1", "true", "yes")
OTP_TTL_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
EMAIL_VERIFICATION_TTL_HOURS = 24


def public_user(conn, user):
    profile = None
    if user["role"] == "worker":
        row = conn.execute(
            "SELECT id, status FROM workers WHERE user_id = ?", (user["id"],)
        ).fetchone()
        if row:
            profile = {"worker_id": row["id"], "status": row["status"]}
    elif user["role"] == "employer":
        row = conn.execute(
            "SELECT id, status FROM employers WHERE id = ?", (user["employer_id"],)
        ).fetchone()
        if row:
            profile = {"employer_id": row["id"], "status": row["status"]}
    payload = {
        "id": user["id"],
        "email": user["email"],
        "phone": user["phone"],
        "role": user["role"],
        "name": user["name"],
        "employer_id": user["employer_id"],
    }
    if profile:
        payload.update(profile)
    return payload


def _find_by_contact(conn, email, phone):
    if email:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    return conn.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()


def _get_client_ip(request: Request) -> str | None:
    if request.client:
        return request.client.host
    return None


@router.post("/login")
def login(payload: LoginRequest, request: Request):
    identifier = payload.email or payload.phone
    ip = _get_client_ip(request)

    # Check for lockout
    locked, remaining = check_login_lockout(identifier, ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Try again in {remaining} minutes.",
        )

    rate_limit(request, "login", 10)
    totp_required = False
    with transaction() as conn:
        row = _find_by_contact(conn, payload.email, payload.phone)
        success = False
        if (
            row is not None
            and row["is_active"]
            and verify_password(payload.password, row["password_hash"])
        ):
            if row["role"] in ("staff", "founder") and is_totp_verified(conn, row["id"]):
                if not payload.totp or not verify_totp_for_user(conn, row["id"], payload.totp):
                    totp_required = True
            if not totp_required:
                success = True
                user = {
                    "id": row["id"],
                    "role": row["role"],
                    "token_version": row["token_version"],
                }
                user_public = public_user(conn, row)
                audit(conn, row["name"] or row["email"] or row["phone"], "Logged in")

                # Create refresh token
                refresh_token = create_refresh_token(conn, row["id"])

                access_token = create_access_token(user)
        record_login_attempt(conn, identifier, ip, success)

    if not success:
        if totp_required:
            raise HTTPException(status_code=401, detail="A valid authenticator code is required.")
        raise HTTPException(status_code=401, detail="Invalid email/phone or password.")

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "refresh_token": refresh_token,
        "refresh_expires_in": REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        "user": user_public,
    }


@router.post("/refresh")
def refresh_token(payload: RefreshRequest, request: Request):
    """Rotate refresh token and issue new access token."""
    ip = _get_client_ip(request)
    with transaction() as conn:
        new_refresh = rotate_refresh_token(conn, payload.refresh_token)
        if not new_refresh:
            raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

        # Get user from the new refresh token
        user_id = verify_refresh_token(conn, new_refresh)
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid refresh token after rotation.")

        row = get_user(conn, user_id)
        if not row or not row["is_active"]:
            raise HTTPException(status_code=401, detail="User account is invalid.")

        user = {
            "id": row["id"],
            "role": row["role"],
            "token_version": row["token_version"],
        }
        user_public = public_user(conn, row)
        access_token = create_access_token(user)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "refresh_token": new_refresh,
        "refresh_expires_in": REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        "user": user_public,
    }


@router.post("/otp/request")
def request_otp(payload: OtpRequest, request: Request):
    rate_limit(request, "otp-request", 5)
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE phone = ? AND is_active = 1", (payload.phone,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="No account uses that phone number.")
        conn.execute(
            """INSERT INTO otps (phone, code_hash, expires_at, attempts, created_at)
               VALUES (?, ?, ?, 0, ?)
               ON CONFLICT(phone) DO UPDATE SET
                 code_hash = excluded.code_hash,
                 expires_at = excluded.expires_at,
                 attempts = 0,
                 created_at = excluded.created_at""",
            (
                payload.phone,
                otp_hash(payload.phone, code),
                iso(utcnow() + timedelta(minutes=OTP_TTL_MINUTES)),
                iso(),
            ),
        )
        conn.execute(
            "INSERT INTO notifications (to_phone, text, created_at) VALUES (?, ?, ?)",
            (
                payload.phone,
                "KAZIPAP: a one-time login code was generated for your account.",
                iso(),
            ),
        )
    if DEV_MODE:
        print(f"[KAZIPAP dev] OTP for {payload.phone}: {code}", file=sys.stderr)
    response = {"sent": True, "expires_in": OTP_TTL_MINUTES * 60}
    if DEV_MODE:
        response["dev_code"] = code
    return response


@router.post("/otp/verify")
def verify_otp(payload: OtpVerify, request: Request):
    identifier = payload.phone
    ip = _get_client_ip(request)

    # Check for lockout
    locked, remaining = check_login_lockout(identifier, ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Try again in {remaining} minutes.",
        )

    rate_limit(request, "otp-verify", 10)
    totp_required = False
    with transaction() as conn:
        record = conn.execute(
            "SELECT * FROM otps WHERE phone = ?", (payload.phone,)
        ).fetchone()
        success = False
        if record is not None and record["expires_at"] >= iso():
            if record["attempts"] < OTP_MAX_ATTEMPTS:
                if otp_matches(payload.phone, payload.code, record["code_hash"]):
                    success = True
                    row = conn.execute(
                        "SELECT * FROM users WHERE phone = ? AND is_active = 1", (payload.phone,)
                    ).fetchone()
                    if row is not None:
                        if row["role"] in ("staff", "founder") and is_totp_verified(conn, row["id"]):
                            if not payload.totp or not verify_totp_for_user(conn, row["id"], payload.totp):
                                success = False
                                totp_required = True
                        if not totp_required:
                            conn.execute("DELETE FROM otps WHERE phone = ?", (payload.phone,))
                            user_public = public_user(conn, row)
                            token_user = {
                                "id": row["id"],
                                "role": row["role"],
                                "token_version": row["token_version"],
                            }
                            audit(conn, row["name"] or row["phone"], "Logged in with a one-time code")
                            refresh_token = create_refresh_token(conn, row["id"])
                            access_token = create_access_token(token_user)
        elif record is not None and record["attempts"] >= OTP_MAX_ATTEMPTS:
            conn.execute("DELETE FROM otps WHERE phone = ?", (payload.phone,))

        if not success and record is not None:
            conn.execute(
                "UPDATE otps SET attempts = attempts + 1 WHERE phone = ?", (payload.phone,)
            )

        record_login_attempt(conn, identifier, ip, success)

    if not success:
        if totp_required:
            raise HTTPException(status_code=401, detail="A valid authenticator code is required.")
        if record and record["attempts"] >= OTP_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="Too many attempts. Request a new code.")
        raise HTTPException(status_code=401, detail="That code is not correct or has expired.")

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "refresh_token": refresh_token,
        "refresh_expires_in": REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        "user": user_public,
    }


@router.post("/logout", status_code=204)
def logout(current=Depends(get_current_user)):
    with transaction() as conn:
        revoke_tokens(conn, current["id"])
        revoke_all_refresh_tokens(conn, current["id"])
        audit(conn, current["name"] or current["email"] or current["phone"], "Logged out")
    return Response(status_code=204)


@router.get("/me")
def me(current=Depends(get_current_user)):
    with reader() as conn:
        return public_user(conn, get_user(conn, current["id"]))


@router.put("/password", status_code=204)
def change_password(payload: PasswordChange, current=Depends(get_current_user)):
    with transaction() as conn:
        row = get_user(conn, current["id"])
        if row["token_version"] is None:
            row["token_version"] = 0
        stored = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (current["id"],)
        ).fetchone()[0]
        if stored and not verify_password(payload.current_password or "", stored):
            raise HTTPException(status_code=400, detail="The current password is not correct.")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(payload.new_password), current["id"]),
        )
        revoke_tokens(conn, current["id"])
        revoke_all_refresh_tokens(conn, current["id"])
        audit(conn, row["name"] or row["email"] or row["phone"], "Changed password")
    return Response(status_code=204)


# Email verification endpoints
@router.post("/email/verify/request")
def request_email_verification(payload: EmailVerificationRequest, request: Request):
    """Send an email verification token."""
    rate_limit(request, "email-verify-request", 3)
    email = payload.email
    with transaction() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ? AND is_active = 1", (email,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="No account uses that email address.")

        # Generate verification token
        token = secrets.token_urlsafe(32)
        import hashlib
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        expires_at = utcnow() + timedelta(hours=EMAIL_VERIFICATION_TTL_HOURS)

        conn.execute(
            """INSERT INTO email_verification_tokens (user_id, token_hash, expires_at, created_at)
               VALUES (?, ?, ?, ?)""",
            (row["id"], token_hash, iso(expires_at), iso()),
        )

        # In production, send email here
        # For now, return token in dev mode
        audit(conn, row["name"] or row["email"], "Requested email verification")

    response = {"sent": True, "expires_in": EMAIL_VERIFICATION_TTL_HOURS * 60 * 60}
    if DEV_MODE:
        response["dev_token"] = token
    return response


@router.post("/email/verify/confirm")
def confirm_email_verification(payload: EmailVerificationVerify):
    """Confirm email verification token."""
    import hashlib
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    with transaction() as conn:
        record = conn.execute(
            """SELECT * FROM email_verification_tokens
               WHERE token_hash = ? AND used = 0 AND expires_at > ?""",
            (token_hash, iso()),
        ).fetchone()
        if not record:
            raise HTTPException(status_code=401, detail="Invalid or expired verification token.")

        # Mark token as used
        conn.execute(
            "UPDATE email_verification_tokens SET used = 1 WHERE id = ?",
            (record["id"],),
        )

        # Update user email verified status (we could add a column, for now just audit)
        conn.execute(
            "UPDATE users SET email = email WHERE id = ?", (record["user_id"],)
        )
        audit(conn, f"user:{record['user_id']}", "Email verified")

    return {"verified": True}


# 2FA (TOTP) endpoints
@router.post("/2fa/enroll")
def enroll_2fa(current=Depends(get_current_user)):
    """Enroll in 2FA - returns secret and provisioning URI."""
    if not current["email"]:
        raise HTTPException(status_code=400, detail="Email required for 2FA enrollment.")

    secret = generate_totp_secret()
    # otpauth://totp/KAZIPAP:user@example.com?secret=SECRET&issuer=KAZIPAP
    uri = f"otpauth://totp/KAZIPAP:{current['email']}?secret={secret}&issuer=KAZIPAP"

    with transaction() as conn:
        store_totp_secret(conn, current["id"], secret)
        audit(conn, current["name"] or current["email"], "Enrolled in 2FA")

    return {"secret": secret, "uri": uri}


@router.post("/2fa/verify")
def verify_2fa(payload: TotpVerify, current=Depends(get_current_user)):
    """Verify a TOTP token and enable 2FA."""
    with transaction() as conn:
        if not verify_totp_for_user(conn, current["id"], payload.token):
            raise HTTPException(status_code=401, detail="Invalid 2FA code.")

        mark_totp_verified(conn, current["id"])
        audit(conn, current["name"] or current["email"], "Enabled 2FA")

    return {"verified": True}


@router.post("/2fa/disable")
def disable_2fa(payload: TotpVerify, current=Depends(get_current_user)):
    """Disable 2FA after verifying a token."""
    with transaction() as conn:
        if not is_totp_verified(conn, current["id"]):
            raise HTTPException(status_code=400, detail="2FA is not enabled.")

        if not verify_totp_for_user(conn, current["id"], payload.token):
            raise HTTPException(status_code=401, detail="Invalid 2FA code.")

        remove_totp_secret(conn, current["id"])
        audit(conn, current["name"] or current["email"], "Disabled 2FA")

    return {"disabled": True}


@router.get("/2fa/status")
def status_2fa(current=Depends(get_current_user)):
    """Get 2FA status for current user."""
    with reader() as conn:
        verified = is_totp_verified(conn, current["id"])
        secret = get_totp_secret(conn, current["id"])
    return {"enabled": verified, "enrolled": secret is not None}


# Session management
@router.get("/sessions")
def list_sessions(current=Depends(get_current_user)):
    """List active refresh token sessions."""
    with reader() as conn:
        sessions = list_refresh_tokens(conn, current["id"])
    return {"sessions": sessions}


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: int, current=Depends(get_current_user)):
    """Revoke a specific session."""
    with transaction() as conn:
        revoke_refresh_token_by_id(conn, session_id, current["id"])
        audit(conn, current["name"] or current["email"], f"Revoked session {session_id}")
    return {"revoked": True}


@router.delete("/sessions")
def revoke_all_sessions(current=Depends(get_current_user)):
    """Revoke all sessions for current user."""
    with transaction() as conn:
        revoke_all_refresh_tokens(conn, current["id"])
        audit(conn, current["name"] or current["email"], "Revoked all sessions")
    return {"revoked": True}
