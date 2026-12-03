"""Legacy user endpoints retained for compatibility."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from db import audit, get_user, iso, reader, transaction, user_record
from schemas import LegacyUserCreate
from security import (
    hash_password,
    rate_limit,
    require_staff,
    get_current_user,
)

router = APIRouter()


def _public(conn, row):
    record = user_record(row)
    record.pop("token_version", None)
    return record


@router.post("/users", status_code=201)
def create_user(payload: LegacyUserCreate, request: Request):
    rate_limit(request, "register", 10)
    try:
        with transaction() as conn:
            cursor = conn.execute(
                """INSERT INTO users (email, phone, role, password_hash, name, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    payload.email,
                    payload.phone,
                    payload.role,
                    hash_password(payload.password),
                    payload.email or payload.phone,
                    iso(),
                ),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            audit(conn, row["name"], "Created a user account")
            return _public(conn, row)
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409, detail="That email or phone number is already registered."
        )


@router.get("/users")
def list_users(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(require_staff),
):
    with reader() as conn:
        rows = conn.execute(
            "SELECT * FROM users ORDER BY id LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
        return [_public(conn, row) for row in rows]


@router.get("/users/{user_id}")
def get_user_by_id(
    user_id: int = Path(gt=0, le=9223372036854775807),
    current: dict = Depends(get_current_user),
):
    if current["id"] != user_id and current["role"] not in ("staff", "founder"):
        raise HTTPException(
            status_code=403, detail="You do not have permission to access this user record."
        )
    with reader() as conn:
        row = get_user(conn, user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="User not found.")
        return _public(conn, row)
