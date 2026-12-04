"""Contact messages, activity log, notification outbox, reports, backups, and system info."""

from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import FileResponse

from db import audit, iso, reader, transaction
from schemas import ContactCreate
from security import rate_limit, require_founder, require_staff
from serializers import audit_dict, contact_dict, notification_dict
from services import invoice_totals
from backup import (
    create_backup, list_backups, restore_backup, verify_backup,
    cleanup_old_backups, resolve_backup_path,
)

public_router = APIRouter()
router = APIRouter()


@public_router.post("/contact", status_code=201)
def create_contact(payload: ContactCreate, request: Request):
    rate_limit(request, "contact", 5)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO contact_messages (name, phone, msg, created_at) VALUES (?, ?, ?, ?)",
            (payload.name, payload.phone, payload.msg[:2000], iso()),
        )
        audit(conn, payload.name, "Sent a website message")
        return {"received": True}


@router.get("/contact")
def list_contact(_: dict = Depends(require_founder)):
    with reader() as conn:
        rows = conn.execute(
            "SELECT * FROM contact_messages ORDER BY id DESC LIMIT 200"
        ).fetchall()
        return [contact_dict(row) for row in rows]


@router.get("/log")
def activity_log(_: dict = Depends(require_staff)):
    with reader() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 300").fetchall()
        return [audit_dict(row) for row in rows]


@router.get("/messages")
def messages(_: dict = Depends(require_staff)):
    with reader() as conn:
        rows = conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 200").fetchall()
        return [notification_dict(row) for row in rows]


@router.get("/reports")
def reports(_: dict = Depends(require_founder)):
    with reader() as conn:
        workers = conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0]
        verified = conn.execute(
            "SELECT COUNT(*) FROM workers WHERE status = 'verified'"
        ).fetchone()[0]
        employers = conn.execute(
            "SELECT COUNT(*) FROM employers WHERE status = 'approved'"
        ).fetchone()[0]
        placements = conn.execute(
            "SELECT COUNT(*) FROM assignments WHERE status = 'accepted'"
        ).fetchone()[0]
        invoices = conn.execute("SELECT * FROM invoices").fetchall()
        invoiced = sum(row["commission"] for row in invoices)
        outstanding = 0
        unpaid = 0
        for invoice in invoices:
            totals = invoice_totals(conn, invoice)
            outstanding += totals["commDue"]
            unpaid += totals["due"]
        return {
            "workers_registered": workers,
            "workers_verified": verified,
            "employers_approved": employers,
            "placements": placements,
            "commission_invoiced": invoiced,
            "commission_outstanding": outstanding,
            "unpaid_invoices": unpaid,
        }


@router.post("/backup", status_code=201)
def create_backup_endpoint(_: dict = Depends(require_founder)):
    """Create a new database backup."""
    try:
        backup_path = create_backup()
        return {"success": True, "filename": backup_path.name, "path": str(backup_path)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backup failed: {e}")


@router.get("/backups")
def list_backups_endpoint(_: dict = Depends(require_founder)):
    """List all available backups."""
    return {"backups": list_backups()}


@router.get("/backups/{filename}/verify")
def verify_backup_endpoint(filename: str, _: dict = Depends(require_founder)):
    """Verify a backup file integrity."""
    try:
        result = verify_backup(filename)
        return result
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid backup filename")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Backup not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Verification failed: {e}")


@router.post("/backups/{filename}/restore")
def restore_backup_endpoint(filename: str, _: dict = Depends(require_founder)):
    """Restore database from backup. WARNING: This replaces the current database."""
    try:
        restore_backup(filename)
        return {"success": True, "message": "Database restored. Restart the application."}
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid backup filename")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Backup not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Restore failed: {e}")


@router.delete("/backups/{filename}")
def delete_backup_endpoint(filename: str, _: dict = Depends(require_founder)):
    """Delete a backup file."""
    try:
        backup_path = resolve_backup_path(filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid backup filename")
    if not backup_path.exists():
        raise HTTPException(status_code=404, detail="Backup not found")
    try:
        backup_path.unlink()
        return {"success": True, "message": "Backup deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Delete failed: {e}")


@router.post("/backups/cleanup")
def cleanup_backups_endpoint(_: dict = Depends(require_founder)):
    """Remove backups older than retention period."""
    removed = cleanup_old_backups()
    return {"success": True, "removed": removed}


@router.get("/system/info")
def system_info(_: dict = Depends(require_founder)):
    """Get system information for monitoring."""
    import platform
    import sys
    import psutil

    # Database size
    from db import DB_PATH
    db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0

    # Disk usage
    disk = psutil.disk_usage("/")

    return {
        "python_version": sys.version,
        "platform": platform.platform(),
        "database_size_bytes": db_size,
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_used_gb": round(disk.used / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "memory_percent": psutil.virtual_memory().percent,
    }
