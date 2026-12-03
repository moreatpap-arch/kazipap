"""Role catalogue management."""

from fastapi import APIRouter, Depends, HTTPException

from db import audit, reader, transaction
from schemas import RoleCreate, RoleHide, RoleUpdate
from security import require_founder
from serializers import role_dict
from services import slug

router = APIRouter()


def _row(conn, role_id):
    return conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()


@router.get("")
def list_roles():
    with reader() as conn:
        return [role_dict(row) for row in conn.execute("SELECT * FROM roles ORDER BY sort").fetchall()]


@router.post("", status_code=201)
def create_role(payload: RoleCreate, current: dict = Depends(require_founder)):
    with transaction() as conn:
        role_id = slug(payload.n)
        while _row(conn, role_id):
            role_id += "x"
        sort = conn.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM roles").fetchone()[0]
        conn.execute(
            "INSERT INTO roles (id, g, n, sk, d, hide, sort) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (role_id, payload.g, payload.n, payload.sk, payload.d, sort),
        )
        audit(conn, current["name"] or "Founder", f"Added role {payload.n}")
        return role_dict(_row(conn, role_id))


@router.patch("/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, current: dict = Depends(require_founder)):
    with transaction() as conn:
        row = _row(conn, role_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Role not found.")
        updates = []
        values = []
        if payload.n is not None:
            name = payload.n.strip()
            if len(name) < 2:
                raise HTTPException(status_code=422, detail="Enter a role name.")
            updates.append("n = ?")
            values.append(name)
        if payload.sk is not None:
            updates.append("sk = ?")
            values.append(payload.sk)
        if payload.d is not None:
            updates.append("d = ?")
            values.append(payload.d.strip())
        if updates:
            values.append(role_id)
            conn.execute(f"UPDATE roles SET {', '.join(updates)} WHERE id = ?", values)
            audit(conn, current["name"] or "Founder", f"Updated role {role_id}")
        return role_dict(_row(conn, role_id))


@router.patch("/{role_id}/hide")
def hide_role(role_id: str, payload: RoleHide, current: dict = Depends(require_founder)):
    with transaction() as conn:
        row = _row(conn, role_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Role not found.")
        conn.execute("UPDATE roles SET hide = ? WHERE id = ?", (1 if payload.hide else 0, role_id))
        audit(
            conn,
            current["name"] or "Founder",
            f"{'Hid' if payload.hide else 'Showed'} role {role_id}",
        )
        return role_dict(_row(conn, role_id))
