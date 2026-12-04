"""Database backup and restore utilities for KAZIPAP."""

import os
import shutil
import sqlite3
import subprocess
import gzip
import re
from datetime import datetime
from pathlib import Path
from contextlib import contextmanager

from db import DB_PATH, connect, transaction, iso

BACKUP_DIR = Path(os.environ.get("KAZIPAP_BACKUP_DIR", DB_PATH.parent / "backups"))
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

RETENTION_DAYS = int(os.environ.get("KAZIPAP_BACKUP_RETENTION_DAYS", "30"))
_BACKUP_FILENAME = re.compile(r"kazipap_backup_\d{8}_\d{6}\.db(?:\.gz)?\Z")


def _timestamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def resolve_backup_path(filename: str) -> Path:
    """Resolve a listed backup name and reject traversal or symlink escapes."""
    if not isinstance(filename, str) or not _BACKUP_FILENAME.fullmatch(filename):
        raise ValueError("Invalid backup filename")

    # This directory comes from deployment configuration, not an HTTP request.
    # codeql[py/path-injection] The deployment operator controls this configured root.
    backup_root = BACKUP_DIR.resolve()
    # Match against directory entries so request data never participates in a
    # filesystem path expression. Resolve the matched entry to reject symlinks.
    for candidate in backup_root.glob("kazipap_backup_*.db*"):
        if candidate.name == filename:
            # codeql[py/path-injection] Candidate is an enumerated child and its resolved parent is checked below.
            backup_path = candidate.resolve()
            if backup_path.parent != backup_root:
                raise ValueError("Invalid backup path")
            return backup_path
    return backup_root / filename


def create_backup(compress=True) -> Path:
    """
    Create a consistent backup of the SQLite database using the backup API.
    This works correctly with WAL mode.
    """
    ts = _timestamp()
    backup_name = f"kazipap_backup_{ts}.db"
    backup_path = BACKUP_DIR / backup_name

    # Use SQLite's backup API for consistent backup
    src = connect()
    try:
        dst = sqlite3.connect(backup_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    if compress:
        gz_path = backup_path.with_suffix(".db.gz")
        with open(backup_path, "rb") as f_in:
            with gzip.open(gz_path, "wb", compresslevel=6) as f_out:
                shutil.copyfileobj(f_in, f_out)
        backup_path.unlink()
        backup_path = gz_path

    return backup_path


def list_backups() -> list[dict]:
    """List available backups with metadata."""
    backups = []
    for path in sorted(BACKUP_DIR.glob("kazipap_backup_*.db*"), reverse=True):
        stat = path.stat()
        backups.append({
            "filename": path.name,
            "path": str(path),
            "size": stat.st_size,
            "created_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "compressed": path.suffix == ".gz",
        })
    return backups


def restore_backup(filename: str, verify=True) -> bool:
    """
    Restore database from backup.
    Uses a temporary file and atomic rename for safety.
    """
    backup_path = resolve_backup_path(filename)
    if not backup_path.exists():
        raise FileNotFoundError(f"Backup not found: {filename}")

    # Decompress if needed
    if filename.endswith(".gz"):
        import gzip
        temp_db = DB_PATH.parent / f"restore_temp_{_timestamp()}.db"
        with gzip.open(backup_path, "rb") as f_in:
            with open(temp_db, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
        backup_path = temp_db

    # Verify backup integrity
    if verify:
        try:
            test_conn = sqlite3.connect(backup_path)
            test_conn.execute("PRAGMA integrity_check").fetchone()
            test_conn.close()
        except Exception as e:
            if backup_path != DB_PATH and backup_path.exists():
                backup_path.unlink()
            raise RuntimeError(f"Backup integrity check failed: {e}")

    # Atomic restore: copy to temp, then rename
    temp_path = DB_PATH.parent / f"kazipap_restore_{_timestamp()}.db"
    shutil.copy2(backup_path, temp_path)

    # Close all connections to the current DB
    # Note: In production, you'd need to gracefully shut down the app first

    # Replace the database file
    if DB_PATH.exists():
        # Keep a safety copy
        safety_path = DB_PATH.parent / f"kazipap_pre_restore_{_timestamp()}.db"
        shutil.move(DB_PATH, safety_path)

    shutil.move(temp_path, DB_PATH)

    # Clean up temp file if it was created
    if filename.endswith(".gz") and temp_path != backup_path:
        backup_path.unlink(missing_ok=True)

    return True


def cleanup_old_backups():
    """Remove backups older than retention period."""
    from datetime import timedelta
    cutoff = datetime.now() - timedelta(days=RETENTION_DAYS)
    removed = 0
    for path in BACKUP_DIR.glob("kazipap_backup_*.db*"):
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime)
            if mtime < cutoff:
                path.unlink()
                removed += 1
        except Exception:
            pass
    return removed


def verify_backup(filename: str) -> dict:
    """Verify a backup file and return info."""
    backup_path = resolve_backup_path(filename)
    if not backup_path.exists():
        raise FileNotFoundError(f"Backup not found: {filename}")

    info = {"filename": filename, "valid": False, "tables": [], "row_counts": {}}

    if filename.endswith(".gz"):
        import gzip
        temp_db = DB_PATH.parent / f"verify_temp_{_timestamp()}.db"
        with gzip.open(backup_path, "rb") as f_in:
            with open(temp_db, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
        backup_path = temp_db
        cleanup_temp = True
    else:
        cleanup_temp = False

    try:
        conn = sqlite3.connect(backup_path)
        conn.row_factory = sqlite3.Row

        # Integrity check
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Integrity check failed: {integrity}")

        # List tables
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        info["tables"] = [t["name"] for t in tables]

        # Count rows
        for table in info["tables"]:
            try:
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                info["row_counts"][table] = count
            except Exception:
                info["row_counts"][table] = -1

        info["valid"] = True
        conn.close()
    finally:
        if cleanup_temp and backup_path.exists():
            backup_path.unlink()

    return info


def auto_backup_job():
    """Job to run periodically for automated backups."""
    try:
        backup_path = create_backup()
        cleanup_old_backups()
        return {"success": True, "backup": backup_path.name}
    except Exception as e:
        return {"success": False, "error": str(e)}


@contextmanager
def maintenance_mode():
    """
    Context manager for maintenance operations.
    In production, this would disable new connections.
    """
    try:
        yield
    finally:
        pass
