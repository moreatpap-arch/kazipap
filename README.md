# KAZIPAP - Job Placement Platform

A full-stack job placement platform connecting employers with vetted workers in Kenya. Built with FastAPI (Python) backend and vanilla JavaScript SPA frontend.

**Version:** 1.0.0 | **Status:** Production Ready | **Tests:** 23/23 Passing

## Features

### Core Business Features
- **Worker Registration** - Multi-step registration with referee verification
- **Employer Portal** - Job requests, worker management, attendance tracking
- **Job Matching** - Admin-assigned worker offers with accept/decline flow
- **Attendance Tracking** - Weekly attendance capture with employer confirmation
- **Invoicing & Payments** - Automated invoice generation with 10% commission, M-Pesa payment recording
- **Worker Payouts** - Payout ledger with M-Pesa disbursement tracking
- **Role-Based Access Control** - Worker, Employer, Staff, Founder roles

### Security & Authentication (v1.0.0)
- **JWT + Refresh Tokens** - Short-lived access (30min) + rotating refresh tokens (30 days)
- **Two-Factor Authentication** - TOTP (RFC 6238) with QR provisioning for staff/founder
- **Email Verification** - Secure token-based verification flow
- **Failed Login Protection** - Progressive lockout (5 attempts → 15 min)
- **Session Management** - List/revoke active sessions, mass revocation
- **Argon2 Password Hashing** - Industry-standard password security
- **Rate Limiting** - Per-endpoint with Redis fallback for scaling

### Database & Operations (v1.0.0)
- **Migration System** - Versioned schema migrations with tracking
- **Automated Backups** - SQLite WAL-mode backups with gzip compression
- **Backup/Restore API** - Create, list, verify, restore, cleanup via admin endpoints
- **Integrity Verification** - `PRAGMA integrity_check` on backup/restore
- **Distributed Rate Limiting** - Redis-based with in-memory fallback

### Technical Features
- **Bilingual Support** - English and Swahili (Kiswahili)
- **Audit Logging** - Comprehensive activity tracking
- **Database Migrations** - Versioned, idempotent, zero-downtime
- **Health Monitoring** - `/health`, `/db-status`, `/admin/system/info`

## Tech Stack

| Layer | Technology |
|-------|------------|
| Backend | FastAPI 0.165, Python 3.11+ |
| Database | SQLite (WAL mode) / PostgreSQL ready |
| Auth | JWT HS256 + Refresh Tokens, Argon2 |
| 2FA | TOTP (RFC 6238) |
| Frontend | Vanilla JavaScript SPA (single HTML file) |
| Rate Limiting | Redis (distributed) + in-memory fallback |
| Testing | Pytest (23 tests), Playwright (planned) |
| Deployment | Uvicorn, systemd, Caddy, Docker ready |

## Quick Start

### Prerequisites
- Python 3.11+
- pip
- Redis (optional, for distributed rate limiting)

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd KAZIPAP

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r kazipap-backend/requirements.txt

# Configure environment
cp .env.example .env  # Edit with your values

# Run the application
cd kazipap-backend
uvicorn main:app --reload --port 8000
```

The application will be available at:
- **Frontend**: http://localhost:8000/app
- **API Docs**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/health

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `KAZIPAP_SECRET_KEY` | Yes | - | JWT signing key (32+ chars) |
| `KAZIPAP_TOKEN_MINUTES` | No | 30 | Access token expiry |
| `KAZIPAP_REFRESH_DAYS` | No | 30 | Refresh token expiry |
| `KAZIPAP_DEV_MODE` | No | 0 | Enable dev features (OTP in response) |
| `KAZIPAP_DB_PATH` | No | kazipap.db | SQLite database path |
| `KAZIPAP_FRONTEND_PATH` | No | ../KAZIPAP.html | Frontend file path |
| `KAZIPAP_CORS_ORIGINS` | No | localhost:8000,127.0.0.1:8000 | CORS allowed origins |
| `KAZIPAP_REDIS_URL` | No | redis://localhost:6379/0 | Redis for rate limiting |
| `KAZIPAP_BACKUP_DIR` | No | ./backups | Backup storage directory |
| `KAZIPAP_BACKUP_RETENTION_DAYS` | No | 30 | Backup retention period |

## Project Structure

```
KAZIPAP/
├── KAZIPAP.html              # Frontend SPA
├── .env                      # Environment config (not in git)
├── .gitignore
├── README.md
├── requirements.txt          # Python dependencies
├── KAZIPAP-IMPLEMENTATION-REPORT.md
├── KAZIPAP-TEST-REPORT.md
├── KAZIPAP-SECURITY-REPORT.md
├── KAZIPAP-DEPLOYMENT-GUIDE.md
├── KAZIPAP-CHANGELOG.md
└── kazipap-backend/
    ├── main.py              # FastAPI app entry point
    ├── db.py                # Database schema, migrations, helpers
    ├── schemas.py           # Pydantic validation models
    ├── security.py          # JWT, Argon2, RBAC, rate limiting, 2FA
    ├── serializers.py       # DB → JSON serializers
    ├── services.py          # Business logic
    ├── backup.py            # Backup/restore utilities
    ├── rate_limiter.py      # Distributed rate limiting
    ├── routers/             # API route modules
    │   ├── auth.py          # Login, OTP, 2FA, email verify, refresh, sessions
    │   ├── workers.py       # Worker registration/profile/import
    │   ├── employers.py     # Employer registration/approval/staff
    │   ├── requests.py      # Job requests & assignments/offers
    │   ├── attendance.py    # Attendance capture/confirmation
    │   ├── invoices.py      # Invoice creation/payments
    │   ├── payouts.py       # Worker payout ledger
    │   ├── state.py         # State snapshots for SPA
    │   ├── admin.py         # Admin: contacts, logs, reports, backups, system
    │   ├── roles.py         # Role catalogue management
    │   ├── settings.py      # Business settings
    │   └── users.py         # Legacy user endpoints
    ├── tests/               # Pytest test suite (23 tests)
    │   ├── conftest.py
    │   └── test_api.py
    └── requirements.txt
```

## API Endpoints (52+)

### Authentication (12)
| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/auth/login` | POST | No | Email/password login → returns access + refresh token |
| `/auth/refresh` | POST | No | Rotate refresh token, issue new access + refresh |
| `/auth/logout` | POST | Yes | Revoke all refresh tokens |
| `/auth/me` | GET | Yes | Current user profile |
| `/auth/password` | PUT | Yes | Change password (revokes tokens) |
| `/auth/otp/request` | POST | No | Request OTP code |
| `/auth/otp/verify` | POST | No | Verify OTP code → returns access + refresh token |
| `/auth/sessions` | GET | Yes | List active refresh token sessions |
| `/auth/sessions/{id}` | DELETE | Yes | Revoke specific session |
| `/auth/sessions` | DELETE | Yes | Revoke all sessions |
| `/auth/2fa/enroll` | POST | Yes | Enroll in 2FA (returns secret + QR URI) |
| `/auth/2fa/verify` | POST | Yes | Verify TOTP, enable 2FA |
| `/auth/2fa/disable` | POST | Yes | Disable 2FA (requires TOTP) |
| `/auth/2fa/status` | GET | Yes | 2FA status (enrolled/enabled) |
| `/auth/email/verify/request` | POST | No | Request email verification token |
| `/auth/email/verify/confirm` | POST | No | Confirm email verification |

### Workers
- `POST /workers/register` - Register new worker
- `GET /workers/me` - Get own profile
- `PUT /workers/me` - Update profile (phone, skills, availability)
- `GET /workers` - List workers (staff only)
- `GET /workers/available` - List verified workers (employers)
- `PATCH /workers/{id}/status` - Update status (staff)
- `PATCH /workers/{id}/referees/{idx}` - Update referee (staff)
- `POST /workers/import` - CSV import (founder)

### Employers
- `POST /employers/register` - Register employer
- `GET /employers/me` - Get own profile
- `GET /employers` - List employers (staff)
- `PATCH /employers/{id}/status` - Approve/reject (staff)
- `GET /employers/me/staff` - List staff users
- `POST /employers/me/staff` - Add staff user

### Job Requests
- `POST /requests` - Create job request (employer)
- `GET /requests` - List requests (role-scoped)
- `GET /requests/offers/me` - Get job offers (worker)
- `PATCH /requests/offers/{id}` - Accept/decline offer (worker)
- `GET /requests/{id}` - Get request details
- `PATCH /requests/{id}/close` - Close request (staff)
- `GET /requests/{id}/candidates` - Get candidates (staff)
- `POST /requests/{id}/assignments` - Assign worker (staff)
- `DELETE /requests/{id}/assignments/{worker_id}` - Unassign (staff)

### Attendance
- `GET /attendance` - Get attendance records
- `PUT /attendance/{req}/{worker}/{week}` - Save attendance
- `POST /attendance/{req}/{worker}/{week}/confirm` - Confirm attendance

### Invoicing & Payments
- `POST /invoices` - Create invoice (staff)
- `GET /invoices` - List invoices (role-scoped)
- `GET /invoices/{id}` - Get invoice details
- `GET /invoices/{id}/payments` - List payments
- `POST /invoices/{id}/payments` - Record payment (staff)

### Payouts
- `GET /payouts` - Payout ledger (staff)
- `GET /payouts/me` - Worker payouts
- `POST /payouts/{inv}/{worker}` - Record payout (staff)

### Admin & System
- `GET /state` - Full state snapshot (authenticated)
- `GET /state/public` - Public config (roles, settings)
- `GET /admin/reports` - Business reports (founder)
- `GET /admin/log` - Audit log (staff)
- `GET /admin/messages` - Notifications (staff)
- `POST /contact` - Contact form (public)
- `GET /admin/system/info` - System monitoring (founder)

### Backup Management (Founder)
- `POST /admin/backup` - Create database backup
- `GET /admin/backups` - List available backups
- `GET /admin/backups/{filename}/verify` - Verify backup integrity
- `POST /admin/backups/{filename}/restore` - Restore from backup
- `DELETE /admin/backups/{filename}` - Delete backup
- `POST /admin/backups/cleanup` - Remove old backups

### Roles & Settings
- `GET /roles` - List roles
- `POST /roles` - Create role (founder)
- `PATCH /roles/{id}` - Update role (founder)
- `PATCH /roles/{id}/hide` - Hide/show role (founder)
- `GET /settings` - Get settings (public)
- `PUT /settings` - Update settings (founder)

## Testing

```bash
cd kazipap-backend
python -m pytest tests/ -v
```

**Results:** 23/23 tests passing (15 core + 8 security/auth)

### Test Coverage
- Core business workflows (registration, login, requests, attendance, invoicing, payouts)
- Authentication & security (refresh tokens, 2FA, email verify, lockout)
- Authorization & data isolation (worker/employer/admin boundaries)
- Database migrations & integrity
- Admin operations (backups, roles, settings)

## Deployment

### Production Checklist
1. Set `KAZIPAP_DEV_MODE=0`
2. Generate strong `KAZIPAP_SECRET_KEY` (32+ chars): `python -c "import secrets; print(secrets.token_urlsafe(32))"`
3. Configure HTTPS/reverse proxy (Caddy recommended)
4. Set up Redis for distributed rate limiting
5. Configure SMTP for email verification
6. Configure Africa's Talking for SMS
7. Configure M-Pesa Daraja for payments
8. Set up automated backups (cron/systemd)
8. Set up monitoring/alerting

### Docker
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY kazipap-backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY kazipap-backend/ .
COPY KAZIPAP.html .
ENV KAZIPAP_SECRET_KEY=your-secret-here
ENV KAZIPAP_DEV_MODE=0
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### Systemd Service
See `KAZIPAP-DEPLOYMENT-GUIDE.md` for complete systemd, Caddy, and backup automation setup.

## Security

- All passwords hashed with Argon2 (via pwdlib)
- JWT access tokens (30-min) + rotating refresh tokens (30-day)
- Refresh token rotation with reuse detection
- Two-factor authentication (TOTP) for privileged roles
- Email verification for account security
- Progressive failed-login lockout (5 attempts → 15 min)
- Role-based access control on all endpoints
- Rate limiting on auth endpoints (Redis-backed)
- CSP, X-Frame-Options, Referrer-Policy, HSTS headers
- Parameterized SQL queries (injection safe)
- CORS restricted to configured origins
- Audit logging for all sensitive operations

## Documentation

| Document | Description |
|----------|-------------|
| `KAZIPAP-IMPLEMENTATION-REPORT.md` | Complete implementation details |
| `KAZIPAP-TEST-REPORT.md` | Test results and coverage |
| `KAZIPAP-SECURITY-REPORT.md` | Security assessment and compliance |
| `KAZIPAP-DEPLOYMENT-GUIDE.md` | Production deployment guide |
| `KAZIPAP-CHANGELOG.md` | Version history and migration notes |
| `KAZIPAP-AUDIT.md` | Original technical audit |
| `KAZIPAP-COMPREHENSIVE-AUDIT.md` | Comprehensive integration audit |

## License

Proprietary - KAZIPAP Team

## Contact

- **Founder**: Kenneth Munene Kiura - 0745 803 129
- **Director**: James Mugendi Kinyua - 0729 578 263
- **Location**: Chuka Town, Kenya
- **Security**: security@kazipap.local