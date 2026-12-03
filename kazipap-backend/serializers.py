"""Convert database rows into the JSON shapes consumed by the SPA."""

import json

from db import to_ms


def _json_list(value):
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


def role_dict(row):
    return {
        "id": row["id"],
        "g": row["g"],
        "n": row["n"],
        "sk": row["sk"],
        "d": row["d"],
        "hide": bool(row["hide"]),
    }


def referees_for(conn, worker_id):
    return conn.execute(
        "SELECT * FROM worker_referees WHERE worker_id = ? ORDER BY idx", (worker_id,)
    ).fetchall()


def worker_dict(conn, row, masked=False):
    referees = [] if masked else [
        {
            "name": ref["name"],
            "rel": ref["rel"] or "",
            "phone": ref["phone"] if not masked else "",
            "village": ref["village"] or "",
            "called": ref["called"] or "",
            "notes": ref["notes"] or "",
        }
        for ref in referees_for(conn, row["id"])
    ]
    return {
        "id": row["id"],
        "name": row["name"],
        "idNo": "" if masked else row["id_no"],
        "dob": "" if masked else row["dob"],
        "gender": "" if masked else row["gender"],
        "phone": "" if masked else row["phone"],
        "alt": "" if masked else (row["alt"] or ""),
        "langs": row["langs"] or "",
        "edu": row["edu"] or "",
        "ward": row["ward"] or "",
        "landmark": "" if masked else (row["landmark"] or ""),
        "elder": "" if masked else (row["elder"] or ""),
        "elderPhone": "" if masked else (row["elder_phone"] or ""),
        "roles": _json_list(row["roles"]),
        "eng": _json_list(row["eng"]),
        "skills": row["skills"] or "",
        "years": row["years"],
        "pastWork": "" if masked else (row["past_work"] or ""),
        "pastEmployer": "" if masked else (row["past_employer"] or ""),
        "pastEmployerPhone": "" if masked else (row["past_employer_phone"] or ""),
        "lic": _json_list(row["lic"]),
        "pay": row["pay"],
        "avail": row["avail"] or "",
        "refs": referees,
        "photo": None if masked else row["photo"],
        "idPhoto": None if masked else row["id_photo"],
        "consent": None if (masked or not row["consent_at"]) else {
            "at": to_ms(row["consent_at"]),
            "name": row["consent_name"] or "",
        },
        "status": row["status"],
        "imported": bool(row["imported"]),
        "at": to_ms(row["created_at"]),
    }


def employer_dict(row):
    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "idno": row["idno"] or "",
        "contact": row["contact"] or "",
        "phone": row["phone"],
        "email": row["email"] or "",
        "address": row["address"] or "",
        "pin": row["pin"] or "",
        "roles": _json_list(row["roles"]),
        "engage": row["engage"] or "",
        "agree": {"at": to_ms(row["agree_at"]), "name": row["agree_name"] or ""},
        "status": row["status"],
        "at": to_ms(row["created_at"]),
    }


def assignment_dict(row):
    return {"wid": row["worker_id"], "status": row["status"], "rate": row["rate"]}


def request_dict(conn, row, worker_id=None):
    assignments = conn.execute(
        "SELECT * FROM assignments WHERE request_id = ? ORDER BY created_at", (row["id"],)
    ).fetchall()
    if worker_id is not None:
        assignments = [a for a in assignments if a["worker_id"] == worker_id]
    return {
        "id": row["id"],
        "empId": row["emp_id"],
        "service": row["service"],
        "roleId": row["role_id"],
        "skilledN": row["skilled_n"],
        "unskilledN": row["unskilled_n"],
        "location": row["location"],
        "start": row["start"],
        "duration": row["duration"],
        "unit": row["unit"],
        "pay": row["pay"],
        "notes": row["notes"] or "",
        "status": row["status"],
        "assigned": [assignment_dict(a) for a in assignments],
        "at": to_ms(row["created_at"]),
    }


def attendance_dict(row):
    return {
        "days": _json_list(row["days"]) or [0, 0, 0, 0, 0, 0],
        "confirmed": bool(row["confirmed"]),
        "by": row["confirmed_by"] or "",
        "at": to_ms(row["confirmed_at"]),
    }


def payment_dict(row):
    return {
        "code": row["code"],
        "amount": row["amount"],
        "at": to_ms(row["created_at"]),
        "by": row["recorded_by"] or "",
    }


def invoice_dict(conn, row, worker_id=None):
    lines = conn.execute(
        "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY name", (row["id"],)
    ).fetchall()
    if worker_id is not None:
        lines = [line for line in lines if line["worker_id"] == worker_id]
    payments = conn.execute(
        "SELECT * FROM payments WHERE invoice_id = ? ORDER BY created_at", (row["id"],)
    ).fetchall()
    line_payload = [
        {
            "wid": line["worker_id"],
            "name": line["name"],
            "days": line["days"],
            "rate": line["rate"],
            "amount": line["amount"],
        }
        for line in lines
    ]
    worker_view = worker_id is not None
    paid_total = sum(payment["amount"] for payment in payments)
    return {
        "id": row["id"],
        "empId": row["employer_id"],
        "reqId": row["request_id"],
        "week": row["week"],
        "unit": row["unit"],
        "lines": line_payload,
        "labour": sum(line["amount"] for line in line_payload) if worker_view else row["labour"],
        "commission": 0 if worker_view else row["commission"],
        "payments": [] if worker_view else [payment_dict(p) for p in payments],
        "labourPaid": paid_total >= row["labour"],
        "at": to_ms(row["created_at"]),
    }


def payout_dict(row):
    return {
        "code": row["code"],
        "at": to_ms(row["created_at"]),
        "amount": row["amount"],
        "by": row["paid_by"] or "",
    }


def notification_dict(row):
    return {"at": to_ms(row["created_at"]), "to": row["to_phone"], "text": row["text"]}


def audit_dict(row):
    return {"at": to_ms(row["at"]), "who": row["who"], "what": row["what"]}


def contact_dict(row):
    return {
        "at": to_ms(row["created_at"]),
        "name": row["name"],
        "phone": row["phone"],
        "msg": row["msg"],
    }
