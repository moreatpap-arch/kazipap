"""Role-scoped state snapshots that keep the existing SPA data model intact."""

from fastapi import APIRouter, Depends

from db import reader, settings_map
from security import get_current_user
from serializers import (
    attendance_dict,
    audit_dict,
    employer_dict,
    invoice_dict,
    notification_dict,
    payout_dict,
    request_dict,
    role_dict,
    worker_dict,
)

router = APIRouter()


def _user_entry(conn, row):
    entry = {
        "id": f"u{row['id']}",
        "role": row["role"],
        "name": row["name"] or row["email"] or row["phone"] or "",
        "phone": row["phone"] or "",
        "email": row["email"] or "",
        "empId": row["employer_id"],
    }
    if row["role"] == "worker":
        worker = conn.execute(
            "SELECT id FROM workers WHERE user_id = ?", (row["id"],)
        ).fetchone()
        if worker:
            entry["id"] = worker["id"]
    return entry


def _worker_for(conn, user_id):
    return conn.execute("SELECT * FROM workers WHERE user_id = ?", (user_id,)).fetchone()


def _employer_for(conn, employer_id):
    return conn.execute("SELECT * FROM employers WHERE id = ?", (employer_id,)).fetchone()


def build_state(conn, current):
    role = current["role"]
    db = {
        "v": 2,
        "users": [],
        "workers": [],
        "employers": [],
        "roles": [role_dict(row) for row in conn.execute("SELECT * FROM roles ORDER BY sort").fetchall()],
        "requests": [],
        "att": {},
        "invoices": [],
        "payouts": {},
        "outbox": [],
        "log": [],
        "settings": settings_map(conn),
        "session": None,
    }

    if role == "worker":
        worker = _worker_for(conn, current["id"])
        frontend_id = worker["id"] if worker else f"u{current['id']}"
        user_entry = {
            "id": frontend_id,
            "role": "worker",
            "name": (worker["name"] if worker else current["name"]) or "",
            "phone": (worker["phone"] if worker else current["phone"]) or "",
            "email": current["email"] or "",
            "empId": None,
        }
        db["users"] = [user_entry]
        db["session"] = frontend_id
        if worker:
            db["workers"] = [worker_dict(conn, worker)]
            requests = conn.execute(
                """SELECT r.* FROM requests r JOIN assignments a ON a.request_id = r.id
                   WHERE a.worker_id = ? ORDER BY r.created_at""",
                (worker["id"],),
            ).fetchall()
            db["requests"] = [request_dict(conn, row, worker["id"]) for row in requests]
            employer_ids = {row["emp_id"] for row in requests}
            for employer_id in employer_ids:
                employer = _employer_for(conn, employer_id)
                if employer:
                    db["employers"].append({"id": employer["id"], "name": employer["name"]})
            attendance = conn.execute(
                "SELECT * FROM attendance WHERE worker_id = ?", (worker["id"],)
            ).fetchall()
            db["att"] = {
                f"{row['request_id']}|{row['worker_id']}|{row['week']}": attendance_dict(row)
                for row in attendance
            }
            invoices = conn.execute(
                """SELECT DISTINCT i.* FROM invoices i JOIN invoice_lines l ON l.invoice_id = i.id
                   WHERE l.worker_id = ? ORDER BY i.created_at""",
                (worker["id"],),
            ).fetchall()
            db["invoices"] = [invoice_dict(conn, row, worker["id"]) for row in invoices]
            payouts = conn.execute(
                "SELECT * FROM payouts WHERE worker_id = ?", (worker["id"],)
            ).fetchall()
            db["payouts"] = {
                f"{row['invoice_id']}|{worker['id']}": payout_dict(row) for row in payouts
            }
            db["outbox"] = [
                notification_dict(row)
                for row in conn.execute(
                    "SELECT * FROM notifications WHERE to_phone = ? ORDER BY id DESC LIMIT 200",
                    (worker["phone"],),
                ).fetchall()
            ]
        return {"user": user_entry, "db": db}

    if role == "employer":
        employer = _employer_for(conn, current["employer_id"]) if current["employer_id"] else None
        frontend_id = f"u{current['id']}"
        user_entry = {
            "id": frontend_id,
            "role": "employer",
            "name": current["name"] or (employer["contact"] if employer else "") or "",
            "phone": current["phone"] or "",
            "email": current["email"] or "",
            "empId": employer["id"] if employer else None,
        }
        db["session"] = frontend_id
        if employer:
            staff = conn.execute(
                "SELECT * FROM users WHERE employer_id = ? ORDER BY id", (employer["id"],)
            ).fetchall()
            db["users"] = [_user_entry(conn, row) for row in staff]
            db["employers"] = [employer_dict(employer)]
            requests = conn.execute(
                "SELECT * FROM requests WHERE emp_id = ? ORDER BY created_at", (employer["id"],)
            ).fetchall()
            db["requests"] = [request_dict(conn, row) for row in requests]
            request_ids = [row["id"] for row in requests]

            assigned_ids = set()
            if request_ids:
                placeholders = ",".join("?" for _ in request_ids)
                assigned_rows = conn.execute(
                    f"SELECT DISTINCT worker_id FROM assignments WHERE request_id IN ({placeholders})",
                    request_ids,
                ).fetchall()
                assigned_ids = {row["worker_id"] for row in assigned_rows}

            worker_map = {}
            for worker_id in assigned_ids:
                worker = conn.execute("SELECT * FROM workers WHERE id = ?", (worker_id,)).fetchone()
                if worker:
                    entry = worker_dict(conn, worker, masked=True)
                    entry["phone"] = worker["phone"]
                    worker_map[worker_id] = entry
            for worker in conn.execute(
                "SELECT * FROM workers WHERE status = 'verified' ORDER BY years DESC"
            ).fetchall():
                if worker["id"] not in worker_map:
                    worker_map[worker["id"]] = worker_dict(conn, worker, masked=True)
            db["workers"] = list(worker_map.values())

            attendance = conn.execute(
                f"SELECT * FROM attendance WHERE request_id IN ({','.join('?' for _ in request_ids)})",
                request_ids,
            ).fetchall() if request_ids else []
            db["att"] = {
                f"{row['request_id']}|{row['worker_id']}|{row['week']}": attendance_dict(row)
                for row in attendance
            }
            db["invoices"] = [
                invoice_dict(conn, row)
                for row in conn.execute(
                    "SELECT * FROM invoices WHERE employer_id = ? ORDER BY created_at",
                    (employer["id"],),
                ).fetchall()
            ]
            phones = [employer["phone"]] + [row["phone"] for row in staff if row["phone"]]
            phones = list(dict.fromkeys(phones))
            db["outbox"] = [
                notification_dict(row)
                for row in conn.execute(
                    f"SELECT * FROM notifications WHERE to_phone IN ({','.join('?' for _ in phones)}) ORDER BY id DESC LIMIT 100",
                    phones,
                ).fetchall()
            ]
        return {"user": user_entry, "db": db}

    # staff and founder
    frontend_id = f"u{current['id']}"
    user_entry = {
        "id": frontend_id,
        "role": role,
        "name": current["name"] or "",
        "phone": current["phone"] or "",
        "email": current["email"] or "",
        "empId": None,
    }
    db["session"] = frontend_id
    db["users"] = [
        _user_entry(conn, row) for row in conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    ]
    db["workers"] = [
        worker_dict(conn, row)
        for row in conn.execute("SELECT * FROM workers ORDER BY created_at").fetchall()
    ]
    db["employers"] = [
        employer_dict(row) for row in conn.execute("SELECT * FROM employers ORDER BY created_at").fetchall()
    ]
    db["requests"] = [
        request_dict(conn, row)
        for row in conn.execute("SELECT * FROM requests ORDER BY created_at").fetchall()
    ]
    db["att"] = {
        f"{row['request_id']}|{row['worker_id']}|{row['week']}": attendance_dict(row)
        for row in conn.execute("SELECT * FROM attendance").fetchall()
    }
    db["invoices"] = [
        invoice_dict(conn, row)
        for row in conn.execute("SELECT * FROM invoices ORDER BY created_at").fetchall()
    ]
    db["payouts"] = {
        f"{row['invoice_id']}|{row['worker_id']}": payout_dict(row)
        for row in conn.execute("SELECT * FROM payouts").fetchall()
    }
    db["outbox"] = [
        notification_dict(row)
        for row in conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 200").fetchall()
    ]
    db["log"] = [
        audit_dict(row)
        for row in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 300").fetchall()
    ]
    return {"user": user_entry, "db": db}


@router.get("")
def full_state(current: dict = Depends(get_current_user)):
    with reader() as conn:
        return build_state(conn, current)


@router.get("/public")
def public_state():
    with reader() as conn:
        return {
            "roles": [role_dict(row) for row in conn.execute("SELECT * FROM roles ORDER BY sort").fetchall()],
            "settings": settings_map(conn),
        }
