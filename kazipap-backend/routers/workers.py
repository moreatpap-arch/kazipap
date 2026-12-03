"""Worker registration, profiles, vetting and CSV import."""

import json
import re
import sqlite3
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from db import audit, iso, new_id, notify, reader, transaction, utcnow
from schemas import (
    ImportBundle,
    RefereeUpdate,
    WorkerProfileUpdate,
    WorkerRegister,
    WorkerStatusUpdate,
    normalize_phone,
)
from security import get_current_user, rate_limit, require_staff, require_worker
from serializers import worker_dict
from services import require_role_slugs

router = APIRouter()
STAFF = ("staff", "founder")


def _worker_row(conn, worker_id):
    return conn.execute("SELECT * FROM workers WHERE id = ?", (worker_id,)).fetchone()


def _my_worker(conn, user_id):
    return conn.execute("SELECT * FROM workers WHERE user_id = ?", (user_id,)).fetchone()


@router.post("/register", status_code=201)
def register_worker(payload: WorkerRegister, request: Request):
    rate_limit(request, "register", 10)
    try:
        with transaction() as conn:
            require_role_slugs(conn, payload.roles)
            if conn.execute(
                "SELECT 1 FROM users WHERE phone = ? OR (email IS NOT NULL AND email = ?)",
                (payload.phone, payload.email),
            ).fetchone():
                raise HTTPException(status_code=409, detail="That phone or email is already registered.")
            if conn.execute(
                "SELECT 1 FROM workers WHERE id_no = ?", (payload.idNo,)
            ).fetchone():
                raise HTTPException(status_code=409, detail="That National ID is already registered.")

            cursor = conn.execute(
                """INSERT INTO users (email, phone, role, password_hash, name, created_at)
                   VALUES (?, ?, 'worker', ?, ?, ?)""",
                (
                    payload.email,
                    payload.phone,
                    None,
                    payload.name,
                    iso(),
                ),
            )
            user_id = cursor.lastrowid
            worker_id = new_id("w")
            conn.execute(
                """INSERT INTO workers (
                    id, user_id, name, id_no, dob, gender, phone, alt, langs, edu, ward,
                    landmark, elder, elder_phone, roles, eng, skills, years, past_work,
                    past_employer, past_employer_phone, lic, pay, avail, photo, id_photo,
                    consent_at, consent_name, status, imported, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'submitted', 0, ?)""",
                (
                    worker_id,
                    user_id,
                    payload.name,
                    payload.idNo,
                    payload.dob.isoformat(),
                    payload.gender,
                    payload.phone,
                    payload.alt,
                    payload.langs,
                    payload.edu,
                    payload.ward,
                    payload.landmark,
                    payload.elder,
                    payload.elderPhone,
                    json.dumps(payload.roles),
                    json.dumps(payload.eng),
                    payload.skills,
                    payload.years,
                    payload.pastWork,
                    payload.pastEmployer,
                    payload.pastEmployerPhone,
                    json.dumps(payload.lic),
                    payload.pay,
                    payload.avail,
                    payload.photo,
                    payload.idPhoto,
                    iso(),
                    payload.sign,
                    iso(),
                ),
            )
            for index, referee in enumerate(payload.refs):
                conn.execute(
                    """INSERT INTO worker_referees
                       (worker_id, idx, name, rel, phone, village, called, notes)
                       VALUES (?, ?, ?, ?, ?, ?, '', '')""",
                    (worker_id, index, referee.name, referee.rel, referee.phone, referee.village),
                )
            if payload.password:
                from security import hash_password

                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hash_password(payload.password), user_id),
                )
            notify(
                conn,
                payload.phone,
                f"Thank you {payload.name.split(' ')[0]}! Your KAZIPAP registration has been received. "
                "We will call your referees and contact you when a job matches your skills. Registration is FREE.",
            )
            audit(conn, payload.name, "Worker registered")
            return {"user_id": user_id, "worker_id": worker_id, "status": "submitted"}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That worker is already registered.")


@router.get("/me")
def my_profile(current: dict = Depends(require_worker)):
    with reader() as conn:
        row = _my_worker(conn, current["id"])
        if row is None:
            raise HTTPException(status_code=404, detail="Your registration could not be found.")
        return worker_dict(conn, row)


@router.put("/me")
def update_profile(payload: WorkerProfileUpdate, current: dict = Depends(require_worker)):
    with transaction() as conn:
        row = _my_worker(conn, current["id"])
        if row is None:
            raise HTTPException(status_code=404, detail="Your registration could not be found.")
        if conn.execute(
            "SELECT 1 FROM users WHERE phone = ? AND id <> ?", (payload.phone, current["id"])
        ).fetchone():
            raise HTTPException(status_code=409, detail="That phone number is used by another account.")
        conn.execute(
            "UPDATE users SET phone = ? WHERE id = ?", (payload.phone, current["id"])
        )
        conn.execute(
            "UPDATE workers SET phone = ?, skills = ?, avail = ? WHERE id = ?",
            (payload.phone, payload.skills, payload.avail, row["id"]),
        )
        audit(conn, row["name"], "Updated own profile")
        updated = _worker_row(conn, row["id"])
        return worker_dict(conn, updated)


@router.get("")
def list_workers(
    status: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(require_staff),
):
    with reader() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM workers WHERE status = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (status, limit, offset),
            ).fetchall()
            total = conn.execute(
                "SELECT COUNT(*) FROM workers WHERE status = ?", (status,)
            ).fetchone()[0]
        else:
            rows = conn.execute(
                "SELECT * FROM workers ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0]
        return {"total": total, "workers": [worker_dict(conn, row) for row in rows]}


@router.get("/available")
def available_workers(
    role: str | None = Query(default=None),
    current: dict = Depends(get_current_user),
):
    if current["role"] != "employer":
        raise HTTPException(status_code=403, detail="Employer access is required.")
    with reader() as conn:
        rows = conn.execute(
            "SELECT * FROM workers WHERE status = 'verified' ORDER BY years DESC"
        ).fetchall()
        if role:
            rows = [row for row in rows if role in json.loads(row["roles"] or "[]")]
        return [worker_dict(conn, row, masked=True) for row in rows]


@router.get("/{worker_id}")
def get_worker(worker_id: str, _: dict = Depends(require_staff)):
    with reader() as conn:
        row = _worker_row(conn, worker_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Worker not found.")
        return worker_dict(conn, row)


@router.patch("/{worker_id}/status")
def set_status(
    worker_id: str,
    payload: WorkerStatusUpdate,
    current: dict = Depends(require_staff),
):
    with transaction() as conn:
        row = _worker_row(conn, worker_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Worker not found.")
        if payload.status in ("referees", "verified"):
            called = [
                ref["called"]
                for ref in conn.execute(
                    "SELECT called FROM worker_referees WHERE worker_id = ?", (worker_id,)
                ).fetchall()
            ]
            if len(called) < 2 or any(value != "Y" for value in called):
                raise HTTPException(
                    status_code=409,
                    detail="Mark both referees as called before changing this status.",
                )
        conn.execute("UPDATE workers SET status = ? WHERE id = ?", (payload.status, worker_id))
        if payload.status == "verified":
            notify(
                conn,
                row["phone"],
                "KAZIPAP: you are now VERIFIED. We will send you job offers that match your skills.",
            )
        if payload.status == "rejected":
            notify(
                conn,
                row["phone"],
                "KAZIPAP: your registration was not approved. Please call 0745 803 129.",
            )
        audit(conn, current["name"] or "Staff", f"{row['name']} set to {payload.status}")
        return {"id": worker_id, "status": payload.status}


@router.patch("/{worker_id}/referees/{index}")
def update_referee(
    worker_id: str,
    payload: RefereeUpdate,
    index: Annotated[int, Path(ge=0, le=1)],
    current: dict = Depends(require_staff),
):
    with transaction() as conn:
        row = _worker_row(conn, worker_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Worker not found.")
        referee = conn.execute(
            "SELECT * FROM worker_referees WHERE worker_id = ? AND idx = ?",
            (worker_id, index),
        ).fetchone()
        if referee is None:
            raise HTTPException(status_code=404, detail="Referee not found.")
        if payload.called is not None:
            conn.execute(
                "UPDATE worker_referees SET called = ? WHERE worker_id = ? AND idx = ?",
                (payload.called, worker_id, index),
            )
        if payload.notes is not None:
            conn.execute(
                "UPDATE worker_referees SET notes = ? WHERE worker_id = ? AND idx = ?",
                (payload.notes[:500], worker_id, index),
            )
        audit(
            conn,
            current["name"] or "Staff",
            f"Updated referee {index + 1} for {row['name']}",
        )
        updated = conn.execute(
            "SELECT * FROM worker_referees WHERE worker_id = ? AND idx = ?",
            (worker_id, index),
        ).fetchone()
        return {
            "worker_id": worker_id,
            "index": index,
            "called": updated["called"],
            "notes": updated["notes"],
        }


@router.post("/import")
def import_workers(payload: ImportBundle, current: dict = Depends(get_current_user)):
    if current["role"] != "founder":
        raise HTTPException(status_code=403, detail="Founder access is required.")
    imported = 0
    skipped = []
    with transaction() as conn:
        for index, row in enumerate(payload.rows):
            line = index + 1
            name = row.name.strip()
            id_no = str(row.id or "").strip()
            if len([part for part in re.split(r"\s+", name) if part]) < 2:
                skipped.append(f"Row {line}: name needs at least two names.")
                continue
            if not re.fullmatch(r"\d{7,8}", id_no):
                skipped.append(f"Row {line}: ID number must be 7 or 8 digits.")
                continue
            try:
                phone = normalize_phone(row.phone)
            except ValueError:
                skipped.append(f"Row {line}: phone is not a valid Kenyan number.")
                continue
            if row.dob:
                try:
                    born = date.fromisoformat(row.dob)
                except ValueError:
                    skipped.append(f"Row {line}: date of birth is invalid.")
                    continue
                age = date.today().year - born.year - (
                    (date.today().month, date.today().day) < (born.month, born.day)
                )
                if age < 18:
                    skipped.append(f"Row {line}: worker is under 18.")
                    continue
            if conn.execute(
                "SELECT 1 FROM users WHERE phone = ? OR (email IS NOT NULL AND email = ?)",
                (phone, ""),
            ).fetchone() or conn.execute(
                "SELECT 1 FROM workers WHERE id_no = ?", (id_no,)
            ).fetchone():
                skipped.append(f"Row {line}: already registered.")
                continue
            known = {role["id"] for role in conn.execute("SELECT id FROM roles").fetchall()}
            roles = [role for role in row.roles if role in known]
            cursor = conn.execute(
                """INSERT INTO users (email, phone, role, password_hash, name, created_at)
                   VALUES (NULL, ?, 'worker', NULL, ?, ?)""",
                (phone, name, iso()),
            )
            worker_id = new_id("w")
            conn.execute(
                """INSERT INTO workers (
                    id, user_id, name, id_no, dob, gender, phone, alt, langs, edu, ward,
                    landmark, elder, elder_phone, roles, eng, skills, years, past_work,
                    past_employer, past_employer_phone, lic, pay, avail, photo, id_photo,
                    consent_at, consent_name, status, imported, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', '', ?, '', '', '', ?, '[]', '', 0, '', '', '', '[]', 0, '', NULL, NULL, NULL, NULL, 'submitted', 1, ?)""",
                (
                    worker_id,
                    cursor.lastrowid,
                    name,
                    id_no,
                    row.dob or "",
                    row.gender or "-",
                    phone,
                    row.village or "",
                    json.dumps(roles),
                    iso(),
                ),
            )
            for idx, (ref_name, ref_phone) in enumerate(
                [(row.referee1_name, row.referee1_phone), (row.referee2_name, row.referee2_phone)]
            ):
                conn.execute(
                    """INSERT INTO worker_referees
                       (worker_id, idx, name, rel, phone, village, called, notes)
                       VALUES (?, ?, ?, '', ?, '', '', '')""",
                    (worker_id, idx, (ref_name or "").strip(), ref_phone or ""),
                )
            imported += 1
        audit(conn, current["name"] or "Founder", f"Imported {imported} workers")
    return {"imported": imported, "skipped": skipped}
