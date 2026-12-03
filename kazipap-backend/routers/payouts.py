"""Worker payout ledger (manual M-Pesa disbursement capture)."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from db import audit, iso, notify, reader, transaction
from schemas import PayoutCreate
from security import get_current_user, require_staff
from services import invoice_totals

router = APIRouter()


def _rows(conn):
    results = {"ready": [], "waiting": [], "paid": []}
    invoices = conn.execute("SELECT * FROM invoices ORDER BY created_at DESC").fetchall()
    for invoice in invoices:
        totals = invoice_totals(conn, invoice)
        lines = conn.execute(
            "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY name", (invoice["id"],)
        ).fetchall()
        for line in lines:
            payout = conn.execute(
                "SELECT * FROM payouts WHERE invoice_id = ? AND worker_id = ?",
                (invoice["id"], line["worker_id"]),
            ).fetchone()
            worker = conn.execute(
                "SELECT phone FROM workers WHERE id = ?", (line["worker_id"],)
            ).fetchone()
            item = {
                "invoice_id": invoice["id"],
                "worker_id": line["worker_id"],
                "name": line["name"],
                "phone": worker["phone"] if worker else "",
                "amount": line["amount"],
                "week": invoice["week"],
                "ready": totals["labourPaid"],
                "paid": payout is not None,
                "code": payout["code"] if payout else None,
            }
            if payout:
                results["paid"].append(item)
            elif totals["labourPaid"]:
                results["ready"].append(item)
            else:
                results["waiting"].append(item)
    return results


@router.get("")
def list_payouts(_: dict = Depends(require_staff)):
    with reader() as conn:
        results = _rows(conn)
        return {
            **results,
            "totals": {
                "ready": sum(item["amount"] for item in results["ready"]),
                "waiting": sum(item["amount"] for item in results["waiting"]),
                "paid": sum(item["amount"] for item in results["paid"]),
            },
        }


@router.get("/me")
def my_payouts(current: dict = Depends(get_current_user)):
    if current["role"] != "worker":
        raise HTTPException(status_code=403, detail="Worker access is required.")
    with reader() as conn:
        worker = conn.execute(
            "SELECT id FROM workers WHERE user_id = ?", (current["id"],)
        ).fetchone()
        if worker is None:
            return []
        rows = conn.execute(
            """SELECT p.*, i.week, i.id AS invoice_id
               FROM payouts p JOIN invoices i ON i.id = p.invoice_id
               WHERE p.worker_id = ? ORDER BY p.created_at DESC""",
            (worker["id"],),
        ).fetchall()
        return [
            {
                "invoice_id": row["invoice_id"],
                "week": row["week"],
                "amount": row["amount"],
                "code": row["code"],
                "at": row["created_at"],
            }
            for row in rows
        ]


@router.post("/{invoice_id}/{worker_id}", status_code=201)
def record_payout(
    invoice_id: str,
    worker_id: str,
    payload: PayoutCreate,
    current: dict = Depends(require_staff),
):
    try:
        with transaction() as conn:
            invoice = conn.execute(
                "SELECT * FROM invoices WHERE id = ?", (invoice_id,)
            ).fetchone()
            if invoice is None:
                raise HTTPException(status_code=404, detail="Invoice not found.")
            line = conn.execute(
                "SELECT * FROM invoice_lines WHERE invoice_id = ? AND worker_id = ?",
                (invoice_id, worker_id),
            ).fetchone()
            if line is None:
                raise HTTPException(status_code=404, detail="This worker is not on the invoice.")
            totals = invoice_totals(conn, invoice)
            if not totals["labourPaid"]:
                raise HTTPException(
                    status_code=409, detail="The employer has not paid the labour yet."
                )
            if conn.execute(
                "SELECT 1 FROM payouts WHERE invoice_id = ? AND worker_id = ?",
                (invoice_id, worker_id),
            ).fetchone():
                raise HTTPException(status_code=409, detail="This worker has already been paid.")
            if conn.execute(
                "SELECT 1 FROM payouts WHERE code = ?", (payload.code,)
            ).fetchone():
                raise HTTPException(status_code=409, detail="That M-Pesa code is already used.")
            conn.execute(
                """INSERT INTO payouts (invoice_id, worker_id, code, amount, paid_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    invoice_id,
                    worker_id,
                    payload.code,
                    line["amount"],
                    current["name"] or "Staff",
                    iso(),
                ),
            )
            worker = conn.execute(
                "SELECT * FROM workers WHERE id = ?", (worker_id,)
            ).fetchone()
            if worker:
                notify(
                    conn,
                    worker["phone"],
                    f"KAZIPAP: you have been paid KES {line['amount']} by M-Pesa ({payload.code}).",
                )
            audit(
                conn,
                current["name"] or "Staff",
                f"Paid out {line['name']} KES {line['amount']}",
            )
            return {
                "invoice_id": invoice_id,
                "worker_id": worker_id,
                "amount": line["amount"],
                "code": payload.code,
            }
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That M-Pesa code is already used.")
