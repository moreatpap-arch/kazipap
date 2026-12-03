"""Invoice creation, commission and M-Pesa payment capture."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from db import audit, iso, next_invoice_id, notify, reader, transaction
from schemas import InvoiceCreate, PaymentCreate
from security import get_current_user, require_staff
from serializers import invoice_dict, payment_dict
from services import build_invoice_lines, commission_for, invoice_totals

router = APIRouter()


def _invoice_row(conn, invoice_id):
    return conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()


def _worker_id(conn, user_id):
    row = conn.execute("SELECT id FROM workers WHERE user_id = ?", (user_id,)).fetchone()
    return row["id"] if row else None


def _can_view(conn, invoice, current, worker_id=None):
    if current["role"] in ("staff", "founder"):
        return
    if current["role"] == "employer" and current["employer_id"] == invoice["employer_id"]:
        return
    if current["role"] == "worker" and worker_id:
        if conn.execute(
            "SELECT 1 FROM invoice_lines WHERE invoice_id = ? AND worker_id = ?",
            (invoice["id"], worker_id),
        ).fetchone():
            return
    raise HTTPException(status_code=403, detail="You do not have access to this invoice.")


@router.post("", status_code=201)
def create_invoice(payload: InvoiceCreate, current: dict = Depends(require_staff)):
    week = payload.week.isoformat()
    with transaction() as conn:
        request = conn.execute(
            "SELECT * FROM requests WHERE id = ?", (payload.requestId,)
        ).fetchone()
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        if conn.execute(
            "SELECT 1 FROM invoices WHERE request_id = ? AND week = ?",
            (payload.requestId, week),
        ).fetchone():
            raise HTTPException(
                status_code=409, detail="An invoice for that request and week already exists."
            )
        lines = build_invoice_lines(conn, request, week)
        if not lines:
            raise HTTPException(
                status_code=422, detail="No days are recorded for that week. Record attendance first."
            )
        labour = sum(line["amount"] for line in lines)
        commission = commission_for(labour)
        invoice_id = next_invoice_id(conn)
        conn.execute(
            """INSERT INTO invoices
               (id, employer_id, request_id, week, unit, labour, commission, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                invoice_id,
                request["emp_id"],
                request["id"],
                week,
                request["unit"],
                labour,
                commission,
                iso(),
            ),
        )
        for line in lines:
            conn.execute(
                """INSERT INTO invoice_lines (invoice_id, worker_id, name, days, rate, amount)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    invoice_id,
                    line["worker_id"],
                    line["name"],
                    line["days"],
                    line["rate"],
                    line["amount"],
                ),
            )
        employer = conn.execute(
            "SELECT * FROM employers WHERE id = ?", (request["emp_id"],)
        ).fetchone()
        if employer:
            notify(
                conn,
                employer["phone"],
                f"KAZIPAP invoice {invoice_id}: KES {labour + commission} due "
                f"(labour {labour} plus commission {commission}).",
            )
        audit(conn, current["name"] or "Staff", f"Created {invoice_id} for {employer['name'] if employer else request['emp_id']}")
        return invoice_dict(conn, _invoice_row(conn, invoice_id))


@router.get("")
def list_invoices(current: dict = Depends(get_current_user)):
    with reader() as conn:
        if current["role"] in ("staff", "founder"):
            rows = conn.execute("SELECT * FROM invoices ORDER BY created_at DESC").fetchall()
            return [invoice_dict(conn, row) for row in rows]
        if current["role"] == "employer":
            rows = conn.execute(
                "SELECT * FROM invoices WHERE employer_id = ? ORDER BY created_at DESC",
                (current["employer_id"],),
            ).fetchall()
            return [invoice_dict(conn, row) for row in rows]
        if current["role"] == "worker":
            worker_id = _worker_id(conn, current["id"])
            if not worker_id:
                return []
            rows = conn.execute(
                """SELECT DISTINCT i.* FROM invoices i
                   JOIN invoice_lines l ON l.invoice_id = i.id
                   WHERE l.worker_id = ? ORDER BY i.created_at DESC""",
                (worker_id,),
            ).fetchall()
            return [invoice_dict(conn, row, worker_id) for row in rows]
        return []


@router.get("/{invoice_id}")
def get_invoice(invoice_id: str, current: dict = Depends(get_current_user)):
    with reader() as conn:
        row = _invoice_row(conn, invoice_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        worker_id = _worker_id(conn, current["id"]) if current["role"] == "worker" else None
        _can_view(conn, row, current, worker_id)
        return invoice_dict(conn, row, worker_id)


@router.get("/{invoice_id}/payments")
def list_payments(invoice_id: str, current: dict = Depends(get_current_user)):
    with reader() as conn:
        row = _invoice_row(conn, invoice_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        worker_id = _worker_id(conn, current["id"]) if current["role"] == "worker" else None
        _can_view(conn, row, current, worker_id)
        rows = conn.execute(
            "SELECT * FROM payments WHERE invoice_id = ? ORDER BY created_at", (invoice_id,)
        ).fetchall()
        return [payment_dict(payment) for payment in rows]


@router.post("/{invoice_id}/payments", status_code=201)
def record_payment(
    invoice_id: str,
    payload: PaymentCreate,
    current: dict = Depends(require_staff),
):
    try:
        with transaction() as conn:
            invoice = _invoice_row(conn, invoice_id)
            if invoice is None:
                raise HTTPException(status_code=404, detail="Invoice not found.")
            if conn.execute(
                "SELECT 1 FROM payments WHERE code = ?", (payload.code,)
            ).fetchone():
                raise HTTPException(status_code=409, detail="That M-Pesa code is already recorded.")
            totals = invoice_totals(conn, invoice)
            if payload.amount > totals["due"]:
                raise HTTPException(status_code=422, detail="That is more than the balance due.")
            conn.execute(
                """INSERT INTO payments (invoice_id, code, amount, recorded_by, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (invoice_id, payload.code, payload.amount, current["name"] or "Staff", iso()),
            )
            employer = conn.execute(
                "SELECT * FROM employers WHERE id = ?", (invoice["employer_id"],)
            ).fetchone()
            if employer:
                notify(
                    conn,
                    employer["phone"],
                    f"KAZIPAP: payment of KES {payload.amount} received for {invoice_id}. Thank you.",
                )
            audit(
                conn,
                current["name"] or "Staff",
                f"Recorded KES {payload.amount} on {invoice_id} ({payload.code})",
            )
            row = conn.execute(
                "SELECT * FROM payments WHERE invoice_id = ? AND code = ?",
                (invoice_id, payload.code),
            ).fetchone()
            return payment_dict(row)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That M-Pesa code is already recorded.")
