"""SQLite access, schema migrations and shared persistence helpers."""

import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("KAZIPAP_DB_PATH", BASE_DIR / "kazipap.db"))
FRONTEND_PATH = Path(
    os.environ.get("KAZIPAP_FRONTEND_PATH", BASE_DIR.parent / "KAZIPAP.html")
)

ROLE_SEED = [
    ("househelp", 0, "House help / nanny", 0, "Cleaning, cooking, laundry and child care in a home."),
    ("cleaner", 0, "Cleaner", 0, "Offices, shops, schools and homes."),
    ("guard", 0, "Security guard", 1, "Day or night guarding of homes, shops and sites."),
    ("shop", 0, "Shop attendant", 0, "Serving customers and stocking shelves."),
    ("salonist", 0, "Salonist", 1, "Hair, braiding and beauty services."),
    ("kinyozi", 0, "Kinyozi attendant", 1, "Barbering and shaving."),
    ("petrol", 0, "Petrol station attendant", 0, "Fuel pump service and forecourt work."),
    ("bartender", 0, "Bartender", 1, "Bar service and stock control."),
    ("carwash", 0, "Carwash attendant", 0, "Washing and cleaning vehicles."),
    ("cook", 0, "Cook / kitchen", 1, "Cooking and kitchen help for homes and hotels."),
    ("event", 0, "Event staff / waiter", 0, "Serving and setup at events."),
    ("driver", 0, "Driver", 1, "Light vehicles and trucks. Licence checked."),
    ("boda", 0, "Boda boda rider", 1, "Motorbike deliveries and transport. Licence checked."),
    ("mason", 1, "Mason / fundi", 1, "Block laying, walling and general building."),
    ("plasterer", 1, "Plasterer", 1, "Wall and floor plastering and finishing."),
    ("steel", 1, "Steel fixer / bar bender", 1, "Cutting, bending and fixing reinforcement steel."),
    ("formwork", 1, "Formwork carpenter", 1, "Building and removing timber formwork."),
    ("foreman", 1, "Foreman / supervisor", 1, "Leads a site crew and reports progress."),
    ("helper", 1, "Mason's helper", 0, "Assists masons, mixes and carries."),
    ("carrier", 1, "Material / water carrier", 0, "Carries bricks, sand, cement and water."),
    ("sitecleaner", 1, "Site cleaner", 0, "Clears rubble and keeps the site tidy."),
    ("watchman", 1, "Watchman", 0, "Watches a site and stores at night."),
    ("farm", 2, "General farm work", 0, "Planting, weeding, harvesting and animal care."),
    ("casual", 2, "Any casual work", 0, "Short tasks of any kind."),
]

SETTINGS_DEFAULTS = {
    "nea": "",
    "email": "",
    "address": "",
    "hours": "",
    "till": "",
    "facebook": "",
    "instagram": "",
    "tiktok": "",
    "maps": "",
}

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE,
        phone TEXT UNIQUE,
        role TEXT NOT NULL,
        password_hash TEXT,
        name TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        token_version INTEGER NOT NULL DEFAULT 0,
        employer_id TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS workers (
        id TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        id_no TEXT NOT NULL UNIQUE,
        dob TEXT NOT NULL,
        gender TEXT NOT NULL,
        phone TEXT NOT NULL,
        alt TEXT,
        langs TEXT,
        edu TEXT,
        ward TEXT,
        landmark TEXT,
        elder TEXT,
        elder_phone TEXT,
        roles TEXT NOT NULL DEFAULT '[]',
        eng TEXT NOT NULL DEFAULT '[]',
        skills TEXT,
        years INTEGER NOT NULL DEFAULT 0,
        past_work TEXT,
        past_employer TEXT,
        past_employer_phone TEXT,
        lic TEXT NOT NULL DEFAULT '[]',
        pay INTEGER NOT NULL DEFAULT 0,
        avail TEXT,
        photo TEXT,
        id_photo TEXT,
        consent_at TEXT,
        consent_name TEXT,
        status TEXT NOT NULL DEFAULT 'submitted',
        imported INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS worker_referees (
        worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE,
        idx INTEGER NOT NULL,
        name TEXT NOT NULL,
        rel TEXT,
        phone TEXT NOT NULL,
        village TEXT,
        called TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (worker_id, idx)
    )""",
    """CREATE TABLE IF NOT EXISTS employers (
        id TEXT PRIMARY KEY,
        owner_user_id INTEGER NOT NULL REFERENCES users(id),
        type TEXT NOT NULL,
        name TEXT NOT NULL,
        idno TEXT,
        contact TEXT,
        phone TEXT NOT NULL,
        email TEXT,
        address TEXT,
        pin TEXT,
        roles TEXT NOT NULL DEFAULT '[]',
        engage TEXT,
        agree_at TEXT,
        agree_name TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS roles (
        id TEXT PRIMARY KEY,
        g INTEGER NOT NULL,
        n TEXT NOT NULL,
        sk INTEGER NOT NULL DEFAULT 0,
        d TEXT NOT NULL DEFAULT '',
        hide INTEGER NOT NULL DEFAULT 0,
        sort INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS requests (
        id TEXT PRIMARY KEY,
        emp_id TEXT NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
        service TEXT NOT NULL,
        role_id TEXT NOT NULL,
        skilled_n INTEGER NOT NULL DEFAULT 0,
        unskilled_n INTEGER NOT NULL DEFAULT 0,
        location TEXT NOT NULL,
        start TEXT NOT NULL,
        duration TEXT NOT NULL,
        unit TEXT NOT NULL,
        pay INTEGER NOT NULL,
        notes TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS assignments (
        request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'offered',
        rate INTEGER NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (request_id, worker_id)
    )""",
    """CREATE TABLE IF NOT EXISTS attendance (
        request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE,
        week TEXT NOT NULL,
        days TEXT NOT NULL DEFAULT '[0,0,0,0,0,0]',
        confirmed INTEGER NOT NULL DEFAULT 0,
        confirmed_by TEXT,
        confirmed_at TEXT,
        PRIMARY KEY (request_id, worker_id, week)
    )""",
    """CREATE TABLE IF NOT EXISTS invoices (
        id TEXT PRIMARY KEY,
        employer_id TEXT NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
        request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        week TEXT NOT NULL,
        unit TEXT NOT NULL,
        labour INTEGER NOT NULL,
        commission INTEGER NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (request_id, week)
    )""",
    """CREATE TABLE IF NOT EXISTS invoice_lines (
        invoice_id TEXT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        worker_id TEXT NOT NULL REFERENCES workers(id),
        name TEXT NOT NULL,
        days INTEGER NOT NULL DEFAULT 0,
        rate INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        PRIMARY KEY (invoice_id, worker_id)
    )""",
    """CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_id TEXT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        code TEXT NOT NULL UNIQUE,
        amount INTEGER NOT NULL,
        recorded_by TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS payouts (
        invoice_id TEXT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        worker_id TEXT NOT NULL REFERENCES workers(id),
        code TEXT NOT NULL UNIQUE,
        amount INTEGER NOT NULL,
        paid_by TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (invoice_id, worker_id)
    )""",
    """CREATE TABLE IF NOT EXISTS otps (
        phone TEXT PRIMARY KEY,
        code_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        to_phone TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        who TEXT NOT NULL,
        what TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS contact_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        msg TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS refresh_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        replaced_by INTEGER REFERENCES refresh_tokens(id)
    )""",
    """CREATE TABLE IF NOT EXISTS login_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        identifier TEXT NOT NULL,
        ip TEXT,
        success INTEGER NOT NULL DEFAULT 0,
        attempted_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_login_attempts_identifier ON login_attempts(identifier)",
    "CREATE INDEX IF NOT EXISTS idx_login_attempts_ip ON login_attempts(ip)",
    """CREATE TABLE IF NOT EXISTS email_verification_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS totp_secrets (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        secret TEXT NOT NULL,
        verified INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_workers_status ON workers(status)",
    "CREATE INDEX IF NOT EXISTS idx_requests_emp ON requests(emp_id)",
    "CREATE INDEX IF NOT EXISTS idx_assignments_worker ON assignments(worker_id)",
    "CREATE INDEX IF NOT EXISTS idx_invoices_emp ON invoices(employer_id)",
    "CREATE INDEX IF NOT EXISTS idx_notifications_phone ON notifications(to_phone)",
]


def utcnow():
    return datetime.now(timezone.utc)


def iso(value=None):
    return (value or utcnow()).isoformat()


def to_ms(value):
    """Convert an ISO timestamp (or epoch number) to epoch milliseconds."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000)
    except ValueError:
        return None


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def transaction():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def reader():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


# Migration tracking
MIGRATIONS = [
    ("001_add_user_columns", """
        ALTER TABLE users ADD COLUMN password_hash TEXT;
        ALTER TABLE users ADD COLUMN name TEXT;
        ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE users ADD COLUMN employer_id TEXT;
    """),
    ("002_add_refresh_token_table", """
        CREATE TABLE IF NOT EXISTS refresh_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            replaced_by INTEGER REFERENCES refresh_tokens(id)
        );
    """),
    ("003_add_login_attempts_table", """
        CREATE TABLE IF NOT EXISTS login_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            identifier TEXT NOT NULL,
            ip TEXT,
            success INTEGER NOT NULL DEFAULT 0,
            attempted_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_login_attempts_identifier ON login_attempts(identifier);
        CREATE INDEX IF NOT EXISTS idx_login_attempts_ip ON login_attempts(ip);
    """),
    ("004_add_email_verification_table", """
        CREATE TABLE IF NOT EXISTS email_verification_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """),
    ("005_add_totp_secrets_table", """
        CREATE TABLE IF NOT EXISTS totp_secrets (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            secret TEXT NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """),
]


def _applied_migrations(conn):
    """Get list of applied migration IDs."""
    try:
        rows = conn.execute("SELECT id FROM schema_migrations").fetchall()
        return {row["id"] for row in rows}
    except sqlite3.OperationalError:
        return set()


def _record_migration(conn, migration_id):
    """Record a migration as applied."""
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations (id, applied_at) VALUES (?, ?)",
        (migration_id, iso()),
    )


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with transaction() as conn:
        conn.execute("PRAGMA journal_mode = WAL")

        # Execute base schema (CREATE TABLE statements) FIRST
        for statement in SCHEMA:
            conn.execute(statement)

        # Create schema_migrations table (in case it's not in SCHEMA)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                id TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)

        applied = _applied_migrations(conn)

        # Run new migrations
        for migration_id, sql in MIGRATIONS:
            if migration_id not in applied:
                for statement in sql.strip().split(";"):
                    stmt = statement.strip()
                    if stmt:
                        try:
                            conn.execute(stmt)
                        except sqlite3.OperationalError as e:
                            # Ignore "duplicate column" errors for ALTER TABLE
                            if "duplicate column" not in str(e).lower():
                                raise
                _record_migration(conn, migration_id)

        # Legacy migrations for backward compatibility (column additions)
        columns = _columns(conn, "users")
        legacy_migrations = {
            "password_hash": "ALTER TABLE users ADD COLUMN password_hash TEXT",
            "name": "ALTER TABLE users ADD COLUMN name TEXT",
            "is_active": "ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1",
            "token_version": "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0",
            "employer_id": "ALTER TABLE users ADD COLUMN employer_id TEXT",
        }
        for column, statement in legacy_migrations.items():
            if column not in columns:
                conn.execute(statement)

        if conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO roles (id, g, n, sk, d, hide, sort) VALUES (?, ?, ?, ?, ?, 0, ?)",
                [(r[0], r[1], r[2], r[3], r[4], i) for i, r in enumerate(ROLE_SEED)],
            )

        for key, value in SETTINGS_DEFAULTS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value)
            )


def new_id(prefix):
    return f"{prefix}{secrets.token_hex(5)}"


def next_invoice_id(conn):
    highest = 0
    for row in conn.execute("SELECT id FROM invoices").fetchall():
        match = re.fullmatch(r"INV-(\d+)", row["id"])
        if match:
            highest = max(highest, int(match.group(1)))
    return f"INV-{highest + 1:03d}"


def user_record(row):
    return {
        "id": row["id"],
        "email": row["email"],
        "phone": row["phone"],
        "role": row["role"],
        "name": row["name"],
        "is_active": bool(row["is_active"]),
        "token_version": row["token_version"],
        "employer_id": row["employer_id"],
        "created_at": row["created_at"],
    }


def get_user(conn, user_id):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return user_record(row) if row else None


def audit(conn, who, what):
    conn.execute(
        "INSERT INTO audit_log (at, who, what) VALUES (?, ?, ?)",
        (iso(), who, what),
    )


def notify(conn, to_phone, text):
    """Queue an outbound notification. A real SMS/email provider is not configured."""
    if not to_phone:
        return
    conn.execute(
        "INSERT INTO notifications (to_phone, text, created_at) VALUES (?, ?, ?)",
        (to_phone, text, iso()),
    )


def settings_map(conn):
    values = dict(SETTINGS_DEFAULTS)
    for row in conn.execute("SELECT key, value FROM settings").fetchall():
        values[row["key"]] = row["value"]
    return values
