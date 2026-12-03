"""Employer registration, approval and account staff."""

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from db import audit, iso, new_id, notify, reader, transaction
from schemas import EmployerRegister, EmployerStaffCreate, EmployerStatusUpdate
from security import get_current_user, hash_password, rate_limit, require_staff
from serializers import employer_dict
from services import require_role_slugs

router = APIRouter()


def _employer_row(conn, employer_id):
    return conn.execute("SELECT * FROM employers WHERE id = ?", (employer_id,)).fetchone()


def _my_employer(conn, user):
    if not user["employer_id"]:
        raise HTTPException(status_code=403, detail="Your account is not linked to an employer.")
    row = _employer_row(conn, user["employer_id"])
    if row is None:
        raise HTTPException(status_code=404, detail="Employer profile not found.")
    return row


@router.post("/register", status_code=201)
def register_employer(payload: EmployerRegister, request: Request):
    rate_limit(request, "register", 10)
    try:
        with transaction() as conn:
            require_role_slugs(conn, payload.roles)
            if conn.execute(
                "SELECT 1 FROM users WHERE phone = ? OR (email IS NOT NULL AND email = ?)",
                (payload.phone, payload.email),
            ).fetchone():
                raise HTTPException(status_code=409, detail="That phone or email already has an account.")
            cursor = conn.execute(
                """INSERT INTO users (email, phone, role, password_hash, name, created_at)
                   VALUES (?, ?, 'employer', ?, ?, ?)""",
                (
                    payload.email,
                    payload.phone,
                    hash_password(payload.password) if payload.password else None,
                    payload.contact,
                    iso(),
                ),
            )
            user_id = cursor.lastrowid
            employer_id = new_id("e")
            conn.execute(
                """INSERT INTO employers (
                    id, owner_user_id, type, name, idno, contact, phone, email, address,
                    pin, roles, engage, agree_at, agree_name, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                (
                    employer_id,
                    user_id,
                    payload.type,
                    payload.name,
                    payload.idno,
                    payload.contact,
                    payload.phone,
                    payload.email,
                    payload.address,
                    payload.pin,
                    json.dumps(payload.roles),
                    payload.engage,
                    iso(),
                    payload.sign,
                    iso(),
                ),
            )
            conn.execute(
                "UPDATE users SET employer_id = ? WHERE id = ?", (employer_id, user_id)
            )
            notify(
                conn,
                payload.phone,
                f"Thank you {payload.contact}! Your KAZIPAP employer account for {payload.name} "
                "is pending approval. We will call you to confirm.",
            )
            audit(conn, payload.name, "Employer signed up")
            return {"user_id": user_id, "employer_id": employer_id, "status": "pending"}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That employer is already registered.")


@router.get("/me")
def my_employer(current: dict = Depends(get_current_user)):
    if current["role"] != "employer":
        raise HTTPException(status_code=403, detail="Employer access is required.")
    with reader() as conn:
        return employer_dict(_my_employer(conn, current))


@router.get("")
def list_employers(_: dict = Depends(require_staff)):
    with reader() as conn:
        rows = conn.execute("SELECT * FROM employers ORDER BY created_at DESC").fetchall()
        return [employer_dict(row) for row in rows]


@router.patch("/{employer_id}/status")
def set_employer_status(
    employer_id: str,
    payload: EmployerStatusUpdate,
    current: dict = Depends(require_staff),
):
    with transaction() as conn:
        row = _employer_row(conn, employer_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Employer not found.")
        conn.execute("UPDATE employers SET status = ? WHERE id = ?", (payload.status, employer_id))
        text = (
            "KAZIPAP: your employer account is APPROVED. You can now request workers."
            if payload.status == "approved"
            else "KAZIPAP: we could not approve your account. Please call 0745 803 129."
        )
        notify(conn, row["phone"], text)
        audit(conn, current["name"] or "Staff", f"{row['name']} {payload.status}")
        return {"id": employer_id, "status": payload.status}


@router.get("/me/staff")
def list_staff(current: dict = Depends(get_current_user)):
    if current["role"] != "employer":
        raise HTTPException(status_code=403, detail="Employer access is required.")
    with reader() as conn:
        employer = _my_employer(conn, current)
        rows = conn.execute(
            "SELECT id, name, phone, email, role FROM users WHERE employer_id = ? ORDER BY id",
            (employer["id"],),
        ).fetchall()
        return [dict(row) for row in rows]


@router.post("/me/staff", status_code=201)
def add_staff(payload: EmployerStaffCreate, current: dict = Depends(get_current_user)):
    if current["role"] != "employer":
        raise HTTPException(status_code=403, detail="Employer access is required.")
    try:
        with transaction() as conn:
            employer = _my_employer(conn, current)
            if conn.execute(
                "SELECT 1 FROM users WHERE phone = ?", (payload.phone,)
            ).fetchone():
                raise HTTPException(status_code=409, detail="That phone number already has an account.")
            cursor = conn.execute(
                """INSERT INTO users (email, phone, role, password_hash, name, employer_id, created_at)
                   VALUES (NULL, ?, 'employer', ?, ?, ?, ?)""",
                (
                    payload.phone,
                    hash_password(payload.password) if payload.password else None,
                    payload.name,
                    employer["id"],
                    iso(),
                ),
            )
            audit(conn, employer["name"], f"Added staff user {payload.name}")
            return {
                "id": cursor.lastrowid,
                "name": payload.name,
                "phone": payload.phone,
                "role": "employer",
            }
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That staff user already exists.")
