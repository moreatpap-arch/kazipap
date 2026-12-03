"""Weekly attendance capture and employer confirmation."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query

from db import audit, iso, reader, transaction
from schemas import AttendanceUpdate
from security import get_current_user
from serializers import attendance_dict
from services import parse_week

router = APIRouter()


def _request_row(conn, request_id):
    return conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()


def _authorize(conn, request, current):
    if current["role"] in ("staff", "founder"):
        return
    if current["role"] != "employer" or current["employer_id"] != request["emp_id"]:
        raise HTTPException(status_code=403, detail="You do not have access to this request.")


def _assignment(conn, request_id, worker_id):
    row = conn.execute(
        "SELECT * FROM assignments WHERE request_id = ? AND worker_id = ?",
        (request_id, worker_id),
    ).fetchone()
    if row is None or row["status"] != "accepted":
        raise HTTPException(status_code=409, detail="That worker is not on this job.")
    return row


@router.get("")
def get_attendance(
    requestId: str = Query(...),
    week: str = Query(...),
    current: dict = Depends(get_current_user),
):
    week_value = parse_week(week)
    with reader() as conn:
        request = _request_row(conn, requestId)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        _authorize(conn, request, current)
        rows = conn.execute(
            "SELECT * FROM attendance WHERE request_id = ? AND week = ?",
            (requestId, week_value),
        ).fetchall()
        return {
            "request_id": requestId,
            "week": week_value,
            "records": {row["worker_id"]: attendance_dict(row) for row in rows},
        }


@router.put("/{request_id}/{worker_id}/{week}")
def save_attendance(
    request_id: str,
    worker_id: str,
    week: str,
    payload: AttendanceUpdate,
    current: dict = Depends(get_current_user),
):
    week_value = parse_week(week)
    with transaction() as conn:
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        _authorize(conn, request, current)
        _assignment(conn, request_id, worker_id)
        existing = conn.execute(
            "SELECT * FROM attendance WHERE request_id = ? AND worker_id = ? AND week = ?",
            (request_id, worker_id, week_value),
        ).fetchone()
        if existing and existing["confirmed"] and current["role"] not in ("staff", "founder"):
            raise HTTPException(
                status_code=409, detail="These days are confirmed and can no longer be edited."
            )
        days = json.dumps([1 if day else 0 for day in payload.days])
        if existing:
            conn.execute(
                "UPDATE attendance SET days = ? WHERE request_id = ? AND worker_id = ? AND week = ?",
                (days, request_id, worker_id, week_value),
            )
        else:
            conn.execute(
                """INSERT INTO attendance (request_id, worker_id, week, days, confirmed)
                   VALUES (?, ?, ?, ?, 0)""",
                (request_id, worker_id, week_value, days),
            )
        if current["role"] in ("staff", "founder"):
            audit(conn, current["name"] or "Staff", f"Attendance {worker_id} {week_value}")
        row = conn.execute(
            "SELECT * FROM attendance WHERE request_id = ? AND worker_id = ? AND week = ?",
            (request_id, worker_id, week_value),
        ).fetchone()
        return attendance_dict(row)


@router.post("/{request_id}/{worker_id}/{week}/confirm")
def confirm_attendance(
    request_id: str,
    worker_id: str,
    week: str,
    current: dict = Depends(get_current_user),
):
    week_value = parse_week(week)
    with transaction() as conn:
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        _authorize(conn, request, current)
        _assignment(conn, request_id, worker_id)
        row = conn.execute(
            "SELECT * FROM attendance WHERE request_id = ? AND worker_id = ? AND week = ?",
            (request_id, worker_id, week_value),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=409, detail="Record the days worked before confirming.")
        days = json.loads(row["days"] or "[]")
        if not any(days):
            raise HTTPException(status_code=409, detail="Tick at least one day first.")
        conn.execute(
            """UPDATE attendance SET confirmed = 1, confirmed_by = ?, confirmed_at = ?
               WHERE request_id = ? AND worker_id = ? AND week = ?""",
            (current["name"] or current["role"], iso(), request_id, worker_id, week_value),
        )
        audit(
            conn,
            current["name"] or current["role"],
            f"Confirmed days {request_id}|{worker_id}|{week_value}",
        )
        row = conn.execute(
            "SELECT * FROM attendance WHERE request_id = ? AND worker_id = ? AND week = ?",
            (request_id, worker_id, week_value),
        ).fetchone()
        return attendance_dict(row)
