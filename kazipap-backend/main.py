"""KAZIPAP FastAPI application.

Run locally:
    set KAZIPAP_SECRET_KEY=...   (required)
    uvicorn main:app --reload --port 8000

The SPA is served at /app and calls this API on the same origin.
"""

import os
import sqlite3
from contextlib import asynccontextmanager
from html.parser import HTMLParser

import jwt
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from db import DB_PATH, FRONTEND_PATH, init_db, reader
from security import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    JWT_AUDIENCE,
    JWT_ISSUER,
    SECRET_KEY,
)
from db import utcnow
from datetime import timedelta

from routers import (
    admin,
    attendance,
    auth,
    employers,
    invoices,
    payouts,
    requests,
    roles,
    settings,
    state,
    users,
    workers,
)

VERSION = "1.0.0"


class _InlineScriptCollector(HTMLParser):
    """Collect inline script text for content security policy hashes."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts = []
        self._script_parts = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self._script_parts = [] if not any(key.lower() == "src" for key, _ in attrs) else None

    def handle_data(self, data):
        if self._script_parts is not None:
            self._script_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._script_parts is not None:
            self.scripts.append("".join(self._script_parts))
            self._script_parts = None


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(
    title="KAZIPAP Backend",
    description="KAZIPAP full-stack API (workers, employers, jobs, attendance, invoicing).",
    version=VERSION,
    lifespan=lifespan,
)

origins = [
    origin.strip()
    for origin in os.environ.get(
        "KAZIPAP_CORS_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000,http://localhost:3000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    max_age=600,
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.exception_handler(sqlite3.Error)
async def database_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "A database error occurred."})


app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(users.router, tags=["users"])
app.include_router(workers.router, prefix="/workers", tags=["workers"])
app.include_router(employers.router, prefix="/employers", tags=["employers"])
app.include_router(requests.router, prefix="/requests", tags=["requests"])
app.include_router(attendance.router, prefix="/attendance", tags=["attendance"])
app.include_router(invoices.router, prefix="/invoices", tags=["invoices"])
app.include_router(payouts.router, prefix="/payouts", tags=["payouts"])
app.include_router(roles.router, prefix="/roles", tags=["roles"])
app.include_router(settings.router, prefix="/settings", tags=["settings"])
app.include_router(state.router, prefix="/state", tags=["state"])
app.include_router(admin.public_router, tags=["public"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])


@app.get("/")
def home():
    return {
        "app": "KAZIPAP Backend",
        "status": "running",
        "version": VERSION,
        "app_url": "/app",
        "docs_url": "/docs",
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/db-status")
def db_status():
    with reader() as conn:
        conn.execute("SELECT 1").fetchone()
    return {"database": "connected", "type": "SQLite"}


@app.get("/app", include_in_schema=False)
def spa():
    if not FRONTEND_PATH.exists():
        raise HTTPException(status_code=404, detail="Frontend file not found.")
    response = FileResponse(FRONTEND_PATH, media_type="text/html", headers={"Cache-Control": "no-store"})
    import base64
    import hashlib

    html = FRONTEND_PATH.read_text(encoding="utf-8")
    parser = _InlineScriptCollector()
    parser.feed(html)
    inline_scripts = parser.scripts
    script_hashes = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii") + "'"
        for script in inline_scripts
    )
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data: https:; "
        "style-src 'self' 'unsafe-inline'; "
        f"script-src 'self' {script_hashes}; script-src-attr 'none'; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'"
    )
    return response


def create_expired_test_token(user_id: int, role: str):
    """Utility used by the legacy token fixture script."""
    issued = utcnow() - timedelta(minutes=10)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": issued,
        "nbf": issued,
        "exp": issued + timedelta(minutes=5),
        "ver": 0,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
