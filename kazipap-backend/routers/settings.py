"""Public business settings (founder-managed)."""

from fastapi import APIRouter, Depends

from db import audit, reader, settings_map, transaction
from schemas import SettingsUpdate
from security import require_founder

router = APIRouter()
ALLOWED = {"nea", "email", "address", "hours", "till", "facebook", "instagram", "tiktok", "maps"}


@router.get("")
def get_settings():
    with reader() as conn:
        return settings_map(conn)


@router.put("")
def update_settings(payload: SettingsUpdate, current: dict = Depends(require_founder)):
    values = {key: value for key, value in payload.model_dump().items() if key in ALLOWED}
    with transaction() as conn:
        for key, value in values.items():
            conn.execute(
                """INSERT INTO settings (key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (key, value or ""),
            )
        audit(conn, current["name"] or "Founder", "Updated business details")
        return settings_map(conn)
