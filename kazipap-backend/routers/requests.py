"""Job requests, candidate matching, offers and assignments."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query

from db import audit, iso, new_id, notify, reader, transaction
from schemas import AssignmentCreate, OfferDecision, RequestCreate
from security import get_current_user, require_staff
from serializers import request_dict, worker_dict
from services import require_role_slugs

router = APIRouter()


def _request_row(conn, request_id):
    return conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()


def _worker_id(conn, user_id):
    row = conn.execute("SELECT id FROM workers WHERE user_id = ?", (user_id,)).fetchone()
    return row["id"] if row else None


def _employer_check(conn, current):
    if current["role"] != "employer" or not current["employer_id"]:
        raise HTTPException(status_code=403, detail="Employer access is required.")
    row = conn.execute(
        "SELECT * FROM employers WHERE id = ?", (current["employer_id"],)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Employer profile not found.")
    return row


def _owner_or_staff(request_row, current):
    if current["role"] in ("staff", "founder"):
        return
    if current["role"] != "employer" or current["employer_id"] != request_row["emp_id"]:
        raise HTTPException(status_code=403, detail="You do not have permission to view this request.")


@router.post("", status_code=201)
def create_request(payload: RequestCreate, current: dict = Depends(get_current_user)):
    if current["role"] != "employer":
        raise HTTPException(status_code=403, detail="Employer access is required.")
    with transaction() as conn:
        employer = _employer_check(conn, current)
        if employer["status"] != "approved":
            raise HTTPException(status_code=403, detail="Your account is pending approval.")
        require_role_slugs(conn, [payload.roleId])
        request_id = new_id("r")
        conn.execute(
            """INSERT INTO requests (
                id, emp_id, service, role_id, skilled_n, unskilled_n, location, start,
                duration, unit, pay, notes, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
            (
                request_id,
                employer["id"],
                payload.service,
                payload.roleId,
                payload.skilledN,
                payload.unskilledN,
                payload.location,
                payload.start.isoformat(),
                payload.duration,
                payload.unit,
                payload.pay,
                payload.notes or "",
                iso(),
            ),
        )
        role_name = conn.execute(
            "SELECT n FROM roles WHERE id = ?", (payload.roleId,)
        ).fetchone()["n"]
        notify(
            conn,
            employer["phone"],
            f"KAZIPAP: we received your request for {role_name}. We will confirm the price shortly.",
        )
        audit(conn, employer["name"], f"Requested workers: {role_name}")
        return request_dict(conn, _request_row(conn, request_id))


@router.get("")
def list_requests(current: dict = Depends(get_current_user)):
    with reader() as conn:
        if current["role"] in ("staff", "founder"):
            rows = conn.execute("SELECT * FROM requests ORDER BY created_at DESC").fetchall()
        elif current["role"] == "employer":
            rows = conn.execute(
                "SELECT * FROM requests WHERE emp_id = ? ORDER BY created_at DESC",
                (current["employer_id"],),
            ).fetchall()
        elif current["role"] == "worker":
            worker_id = _worker_id(conn, current["id"])
            if worker_id is None:
                return []
            rows = conn.execute(
                """SELECT r.* FROM requests r
                   JOIN assignments a ON a.request_id = r.id
                   WHERE a.worker_id = ? ORDER BY r.created_at DESC""",
                (worker_id,),
            ).fetchall()
            return [request_dict(conn, row, worker_id) for row in rows]
        else:
            return []
        return [request_dict(conn, row) for row in rows]


@router.get("/offers/me")
def my_offers(current: dict = Depends(get_current_user)):
    if current["role"] != "worker":
        raise HTTPException(status_code=403, detail="Worker access is required.")
    with reader() as conn:
        worker_id = _worker_id(conn, current["id"])
        if worker_id is None:
            return []
        rows = conn.execute(
            """SELECT r.*, a.status AS assignment_status, a.rate AS assignment_rate
               FROM requests r JOIN assignments a ON a.request_id = r.id
               WHERE a.worker_id = ? AND a.status = 'offered'
               ORDER BY r.created_at DESC""",
            (worker_id,),
        ).fetchall()
        results = []
        for row in rows:
            request = request_dict(conn, row, worker_id)
            results.append(
                {
                    "request": request,
                    "assignment": {
                        "wid": worker_id,
                        "status": row["assignment_status"],
                        "rate": row["assignment_rate"],
                    },
                }
            )
        return results


@router.patch("/offers/{request_id}")
def decide_offer(
    request_id: str,
    payload: OfferDecision,
    current: dict = Depends(get_current_user),
):
    if current["role"] != "worker":
        raise HTTPException(status_code=403, detail="Worker access is required.")
    with transaction() as conn:
        worker_id = _worker_id(conn, current["id"])
        if worker_id is None:
            raise HTTPException(status_code=404, detail="Worker profile not found.")
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        assignment = conn.execute(
            "SELECT * FROM assignments WHERE request_id = ? AND worker_id = ?",
            (request_id, worker_id),
        ).fetchone()
        if assignment is None or assignment["status"] != "offered":
            raise HTTPException(status_code=409, detail="That offer is no longer open.")
        conn.execute(
            "UPDATE assignments SET status = ?, updated_at = ? WHERE request_id = ? AND worker_id = ?",
            (payload.action, iso(), request_id, worker_id),
        )
        if payload.action == "accepted":
            employer = conn.execute(
                "SELECT * FROM employers WHERE id = ?", (request["emp_id"],)
            ).fetchone()
            worker = conn.execute("SELECT * FROM workers WHERE id = ?", (worker_id,)).fetchone()
            if employer and worker:
                first = worker["name"].split(" ")[0]
                last_initial = worker["name"].split(" ")[-1][0]
                notify(
                    conn,
                    employer["phone"],
                    f"KAZIPAP: {first} {last_initial}. accepted your job offer for "
                    f"{request['location']}.",
                )
        worker = conn.execute("SELECT name FROM workers WHERE id = ?", (worker_id,)).fetchone()
        audit(
            conn,
            worker["name"] if worker else "Worker",
            f"{payload.action.capitalize()} an offer for {request_id}",
        )
        return {"request_id": request_id, "status": payload.action}


@router.get("/{request_id}")
def get_request(request_id: str, current: dict = Depends(get_current_user)):
    with reader() as conn:
        row = _request_row(conn, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        worker_id = _worker_id(conn, current["id"]) if current["role"] == "worker" else None
        if current["role"] != "worker":
            _owner_or_staff(row, current)
        else:
            assigned = conn.execute(
                "SELECT 1 FROM assignments WHERE request_id = ? AND worker_id = ?",
                (request_id, worker_id),
            ).fetchone()
            if not assigned:
                raise HTTPException(status_code=403, detail="You do not have access to this request.")
        return request_dict(conn, row, worker_id if current["role"] == "worker" else None)


@router.patch("/{request_id}/close")
def close_request(request_id: str, current: dict = Depends(require_staff)):
    with transaction() as conn:
        row = _request_row(conn, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        conn.execute("UPDATE requests SET status = 'closed' WHERE id = ?", (request_id,))
        audit(conn, current["name"] or "Staff", f"Closed request {request_id}")
        return {"id": request_id, "status": "closed"}


@router.get("/{request_id}/candidates")
def candidates(
    request_id: str,
    all: bool = Query(default=False),
    _: dict = Depends(require_staff),
):
    with reader() as conn:
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        rows = conn.execute("SELECT * FROM workers WHERE status = 'verified'").fetchall()
        assigned = {
            row["worker_id"]
            for row in conn.execute(
                "SELECT worker_id FROM assignments WHERE request_id = ?", (request_id,)
            ).fetchall()
        }
        result = []
        for row in rows:
            if row["id"] in assigned:
                continue
            roles = json.loads(row["roles"] or "[]")
            if not all and request["role_id"] not in roles:
                continue
            result.append(worker_dict(conn, row))
        return result


@router.post("/{request_id}/assignments", status_code=201)
def assign_worker(
    request_id: str,
    payload: AssignmentCreate,
    current: dict = Depends(require_staff),
):
    with transaction() as conn:
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        if request["status"] == "closed":
            raise HTTPException(status_code=409, detail="This request is closed.")
        worker = conn.execute(
            "SELECT * FROM workers WHERE id = ?", (payload.workerId,)
        ).fetchone()
        if worker is None:
            raise HTTPException(status_code=404, detail="Worker not found.")
        if worker["status"] != "verified":
            raise HTTPException(status_code=409, detail="Only verified workers can be offered work.")
        if conn.execute(
            "SELECT 1 FROM assignments WHERE request_id = ? AND worker_id = ?",
            (request_id, payload.workerId),
        ).fetchone():
            raise HTTPException(status_code=409, detail="That worker is already assigned.")
        conn.execute(
            """INSERT INTO assignments (request_id, worker_id, status, rate, created_at, updated_at)
               VALUES (?, ?, 'offered', ?, ?, ?)""",
            (request_id, payload.workerId, payload.rate, iso(), iso()),
        )
        if request["status"] == "open":
            conn.execute("UPDATE requests SET status = 'matched' WHERE id = ?", (request_id,))
        role_name = conn.execute(
            "SELECT n FROM roles WHERE id = ?", (request["role_id"],)
        ).fetchone()["n"]
        notify(
            conn,
            worker["phone"],
            f"KAZIPAP job offer: {role_name}, KES {payload.rate} per {request['unit']}, "
            f"{request['location']}. Log in to accept.",
        )
        audit(
            conn,
            current["name"] or "Staff",
            f"Offered {worker['name']} the {role_name} job",
        )
        return {
            "request_id": request_id,
            "worker_id": payload.workerId,
            "status": "offered",
            "rate": payload.rate,
        }


@router.delete("/{request_id}/assignments/{worker_id}", status_code=204)
def unassign_worker(
    request_id: str,
    worker_id: str,
    current: dict = Depends(require_staff),
):
    with transaction() as conn:
        request = _request_row(conn, request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="Request not found.")
        result = conn.execute(
            "DELETE FROM assignments WHERE request_id = ? AND worker_id = ?",
            (request_id, worker_id),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Assignment not found.")
        remaining = conn.execute(
            "SELECT COUNT(*) FROM assignments WHERE request_id = ?", (request_id,)
        ).fetchone()[0]
        if remaining == 0 and request["status"] == "matched":
            conn.execute("UPDATE requests SET status = 'open' WHERE id = ?", (request_id,))
        audit(conn, current["name"] or "Staff", f"Removed an assignment from {request_id}")
        return None
