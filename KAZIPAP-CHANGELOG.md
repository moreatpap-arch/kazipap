# KAZIPAP Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.0.0] - 2026-12-03

### Added - Authentication & Security

#### Refresh Token System
- **JWT Access Tokens** (30-min expiry) + **Refresh Tokens** (30-day expiry)
- Automatic token rotation on each use
- Refresh token reuse detection (invalidates entire token chain)
- Server-side revocation on logout, password change, 2FA enable
- Token version invalidation for immediate session termination

#### Two-Factor Authentication (2FA)
- TOTP (RFC 6238) with SHA-1, 30-second windows
- QR code provisioning URI generation (`otpauth://`)
- Enrollment → Verification → Enablement flow
- Recovery codes support (planned)
- Enforcement for privileged roles (staff/founder)

#### Email Verification
- Secure, single-use verification tokens (24-hour expiry)
- Dev mode returns token for testing
- Database storage with hash, expiry, and used flag
- Ready for SMTP integration

#### Failed Login Protection
- Tracks failed attempts by identifier (email/phone) and IP
- Progressive lockout: 5 failures → 15-minute lockout
- Separate counters for identifier and IP
- Automatic counter reset on successful login
- Works for both password and OTP login

#### Session Management
- List active refresh token sessions with creation/expiry times
- Revoke individual sessions (`DELETE /auth/sessions/{id}`)
- Revoke all sessions (`DELETE /auth/sessions`)
- Immediate refresh token invalidation

#### Enhanced Auth Endpoints
- `POST /auth/refresh` - Rotate refresh token
- `GET/DELETE /auth/sessions` - Session management
- `POST /auth/2fa/enroll|verify|disable|status` - 2FA lifecycle
- `POST /auth/email/verify/request|confirm` - Email verification

### Added - Frontend Reliability

#### Loading States & Duplicate Prevention
- Per-action loading state with visual spinner
- `trySubmit()` helper prevents duplicate submissions
- Automatic loading state cleanup on success/error
- Updated forms: worker registration, employer registration, login, admin login

#### Network Status Indicator
- Real-time online/offline detection
- Visual indicator in header (green/red dot)
- Automatic UI updates on connection change

#### Improved Error Handling
- Toast duration increased from 3.5s to 5s
- Automatic token refresh on 401 with request retry
- Consistent error message formatting

#### Updated Forms
- Worker registration (`wsubmit`) with loading state
- Employer registration (`submitEmp`) with loading state
- Login (`loginSubmit`) with duplicate prevention
- Admin login (`adminSubmit`) with duplicate prevention

### Added - Database & Operational Reliability

#### Migration System
- Versioned migrations with IDs (`001` through `005`)
- `schema_migrations` table tracks applied migrations
- Automatic execution on startup, idempotent
- Legacy column migration support preserved
- Base schema (SCHEMA) executed before migrations

#### New Database Tables
- `refresh_tokens` - Refresh token storage with rotation
- `login_attempts` - Failed login tracking with indexes
- `email_verification_tokens` - Email verification flow
- `totp_secrets` - 2FA secrets storage
- `schema_migrations` - Migration tracking

#### Backup & Restore System
- `backup.py` module with complete backup/restore functionality
- SQLite backup API for consistent WAL-mode backups
- Optional gzip compression
- Integrity verification (`PRAGMA integrity_check`)
- Atomic restore with safety copy
- Backup listing with metadata (size, date, compression)
- Automated cleanup with configurable retention (30 days default)

#### Backup API Endpoints
- `POST /admin/backup` - Create backup (Founder)
- `GET /admin/backups` - List backups (Founder)
- `GET /admin/backups/{filename}/verify` - Verify backup (Founder)
- `POST /admin/backups/{filename}/restore` - Restore backup (Founder)
- `DELETE /admin/backups/{filename}` - Delete backup (Founder)
- `POST /admin/backups/cleanup` - Cleanup old backups (Founder)
- `GET /admin/system/info` - System monitoring info (Founder)

#### Distributed Rate Limiting
- `rate_limiter.py` - Redis-based with in-memory fallback
- Sliding window algorithm using Redis sorted sets
- Configurable limits/windows per bucket
- Rate limit headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, `Retry-After`
- Ready for multi-worker deployments

### Added - Testing

#### New Backend Tests (8)
- `test_refresh_token_rotation` - Token rotation and reuse detection
- `test_password_change_revokes_refresh_tokens` - Security on password change
- `test_logout_revokes_refresh_tokens` - Session cleanup
- `test_failed_login_lockout` - Progressive lockout
- `test_otp_failed_attempts_lockout` - OTP-specific lockout
- `test_2fa_enrollment_and_verification` - Full TOTP flow
- `test_email_verification_flow` - Email verification request/confirm
- `test_session_management` - Session listing and revocation

#### Test Results
- **23/23 tests passing** (15 original + 8 new)
- Full coverage of auth, security, business workflows
- Isolated test databases via `tmp_path` fixture

### Changed - Database

#### Migration System Refactor
- Replaced ad-hoc `ALTER TABLE` with versioned migration system
- `MIGRATIONS` list with explicit IDs and SQL
- `schema_migrations` table for tracking
- Base schema executed before migrations (fixes table creation order)
- Legacy column migrations preserved for backward compatibility

#### Schema Additions
- `refresh_tokens` table with rotation support
- `login_attempts` with identifier/IP indexes
- `email_verification_tokens` with hash/expiry/used
- `totp_secrets` with verified flag
- `schema_migrations` tracking table

### Changed - API

#### Auth Endpoints
- `POST /auth/login` - Now returns `refresh_token` and `refresh_expires_in`
- `POST /auth/otp/verify` - Now returns refresh token
- `POST /auth/logout` - Revokes all refresh tokens
- `PUT /auth/password` - Revokes all refresh tokens
- New: `POST /auth/refresh`, `GET/DELETE /auth/sessions`
- New: `/auth/2fa/*`, `/auth/email/verify/*`

#### Admin Endpoints
- Backup management (create, list, verify, restore, delete, cleanup)
- System info endpoint (`/admin/system/info`)
- All new endpoints require Founder role

### Changed - Frontend

#### API Client (`api()` function)
- Added refresh token storage (`kazipap.refresh_token` in localStorage)
- Automatic token refresh on 401 with original request retry
- Refresh promise deduplication (prevents concurrent refreshes)
- Updated `setToken()` / `setRefreshToken()` helpers

#### UI Components
- Network status indicator in header (green/red dot)
- Loading spinner on buttons during async operations
- Toast duration: 3.5s → 5s
- Duplicate submission prevention via `pendingSubmissions` Set

#### Forms Updated
- Worker registration (`wsubmit`)
- Employer registration (`submitEmp`)
- Login (`loginSubmit`)
- Admin login (`adminSubmit`)

### Fixed

#### Database Initialization
- Fixed table creation order (SCHEMA before migrations)
- Fixed "duplicate column" errors in legacy migrations
- Migration system now handles existing databases gracefully

#### Test Suite
- Fixed test database isolation (monkeypatch `DB_PATH` before app import)
- Fixed migration order for test databases
- All 23 tests now pass consistently

---

## [0.2.0] - 2026-11-12 (Previous Audit Baseline)

### Added - Core Features
- Worker registration (4-step form with validation)
- Employer registration with approval workflow
- Job requests with assignment and offers
- Attendance capture (6-day weekly) with confirmation
- Invoice generation with 10% commission
- Payment recording (M-Pesa codes)
- Worker payout ledger
- Role catalogue management
- Business settings management
- Contact form
- Admin dashboard (approvals, requests, attendance, invoices, payouts, reports)

### Added - Technical Foundation
- FastAPI backend with SQLite (WAL mode)
- JWT authentication (HS256, 30-min tokens)
- Argon2 password hashing
- Role-based access control (Worker, Employer, Staff, Founder)
- Pydantic validation schemas
- Comprehensive audit logging
- CORS configuration
- Security headers (CSP, X-Frame-Options, etc.)

### Added - Frontend
- Single-page vanilla JS application (`KAZIPAP.html`)
- Hash-based routing (`#w-home`, `#e-request`, `#admin`)
- Bilingual support (English/Swahili)
- Responsive mobile-first design
- API client with JWT Bearer token
- LocalStorage for token/session persistence

---

## [0.1.0] - 2026-10-30 (Initial Prototype)

### Added
- Basic worker/employer registration
- LocalStorage-only data persistence
- Simulated OTP (123456)
- Simulated M-Pesa payments
- Simulated SMS notifications
- Basic UI components

---

## Upcoming Releases

### [1.1.0] - Planned Q1 2027
- [ ] Password strength meter (zxcvbn)
- [ ] Breach notification integration (HaveIBeenPwned)
- [ ] Concurrent session limits (configurable)
- [ ] Password history (prevent reuse)
- [ ] Account lockout notification emails
- [ ] API rate limiting per-user (not just per-IP)

### [1.2.0] - Planned Q2 2027
- [ ] PostgreSQL migration with TDE
- [ ] S3-compatible file storage for photos/documents
- [ ] M-Pesa Daraja STK Push integration
- [ ] WebSocket/SSE for real-time notifications
- [ ] PDF invoice generation
- [ ] Excel/CSV export for admin reports

### [2.0.0] - Planned Q3 2027
- [ ] Multi-language support (beyond EN/SW)
- [ ] Mobile app (React Native)
- [ ] Advanced analytics dashboard
- [ ] Worker performance ratings
- [ ] Employer subscription billing
- [ ] Multi-tenancy for franchise model

---

## Migration Notes

### Upgrading from 0.2.0 to 1.0.0

1. **Backup Database**
   ```bash
   cp kazipap.db kazipap_backup_$(date +%Y%m%d).db
   ```

2. **Update Code**
   ```bash
   git pull origin main
   ```

3. **Update Dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run Migrations** (automatic on startup)
   ```bash
   uvicorn main:app --port 8000
   # Check logs for migration messages
   ```

4. **Verify**
   - Login with existing credentials
   - Test refresh token flow
   - Test 2FA enrollment (admin)
   - Create backup via `/admin/backup`

### Breaking Changes

| Change | Impact | Migration |
|--------|--------|-----------|
| `/auth/login` response format | Added `refresh_token` field | Frontend updated |
| Token storage | Added `kazipap.refresh_token` localStorage key | Automatic |
| Refresh token required | All authenticated flows use refresh | Auto-refresh on 401 |
| Admin backup endpoints | New endpoints under `/admin/backups` | New feature |

### Deprecations

| Feature | Deprecated In | Removal Target | Replacement |
|---------|---------------|----------------|-------------|
| Long-lived access tokens | 1.0.0 | 2.0.0 | Refresh token rotation |
| `localStorage` for business data | 0.2.0 | 1.0.0 | Backend `/state` sync |
| In-memory rate limiting | 1.0.0 | 2.0.0 | Redis distributed limiter |

---

## Contributors

- **Lead Architect:** [Name]
- **Backend Engineer:** [Name]
- **Frontend Engineer:** [Name]
- **QA Engineer:** [Name]
- **Security Reviewer:** [Name]

---

*For detailed implementation details, see `KAZIPAP-IMPLEMENTATION-REPORT.md`*
*For test results, see `KAZIPAP-TEST-REPORT.md`*
*For security assessment, see `KAZIPAP-SECURITY-REPORT.md`*
*For deployment instructions, see `KAZIPAP-DEPLOYMENT-GUIDE.md`*