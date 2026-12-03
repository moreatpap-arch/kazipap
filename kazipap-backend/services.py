"""Shared business rules (invoicing, payouts, OTP hashing, role ids)."""

import hashlib
import hmac
import json
import re
from datetime import date

from fastapi import HTTPException

from security import SECRET_KEY

COMMISSION_RATE = 0.10


def otp_hash(phone, code):
    message = f"{phone}:{code}".encode()
    return hmac.new(SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def otp_matches(phone, code, stored):
    return hmac.compare_digest(otp_hash(phone, code), stored or "")


def parse_week(value):
    try:
        week = date.fromisoformat(str(value))
    except ValueError:
        raise HTTPException(status_code=422, detail="Week must be a date, for example 2026-01-05.")
    if week.weekday() != 0:
        raise HTTPException(status_code=422, detail="Week must be a Monday.")
    return week.isoformat()


def load_list(value):
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


def invoice_totals(conn, invoice):
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE invoice_id = ?",
        (invoice["id"],),
    ).fetchone()[0]
    labour = invoice["labour"]
    commission = invoice["commission"]
    total = labour + commission
    due = max(0, total - paid)
    return {
        "paid": paid,
        "total": total,
        "due": due,
        "labourPaid": paid >= labour,
        "commDue": max(0, commission - max(0, paid - labour)),
        "status": "Paid" if due == 0 else "Unpaid",
    }


def build_invoice_lines(conn, request, week):
    assignments = conn.execute(
        "SELECT * FROM assignments WHERE request_id = ? AND status = 'accepted' ORDER BY created_at",
        (request["id"],),
    ).fetchall()
    lines = []
    for assignment in assignments:
        worker = conn.execute(
            "SELECT * FROM workers WHERE id = ?", (assignment["worker_id"],)
        ).fetchone()
        if worker is None:
            continue
        if request["unit"] == "month":
            days = 0
            amount = assignment["rate"]
        else:
            record = conn.execute(
                "SELECT days FROM attendance WHERE request_id = ? AND worker_id = ? AND week = ?",
                (request["id"], assignment["worker_id"], week),
            ).fetchone()
            days = len([day for day in load_list(record["days"]) if day]) if record else 0
            amount = days * assignment["rate"]
        if amount > 0:
            lines.append(
                {
                    "worker_id": worker["id"],
                    "name": worker["name"],
                    "days": days,
                    "rate": assignment["rate"],
                    "amount": amount,
                }
            )
    return lines


def commission_for(labour):
    return int(round(labour * COMMISSION_RATE))


def slug(value):
    base = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return base or "role"


def require_role_slugs(conn, role_ids):
    known = {row["id"] for row in conn.execute("SELECT id FROM roles").fetchall()}
    missing = [role for role in role_ids if role not in known]
    if missing:
        raise HTTPException(status_code=422, detail=f"Unknown role: {missing[0]}.")
