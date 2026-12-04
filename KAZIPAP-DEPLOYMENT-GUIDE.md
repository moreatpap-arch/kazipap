# KAZIPAP Deployment Guide

**Version:** 1.0.0  
**Date:** 2026-12-03

---

## Overview

This guide covers deploying KAZIPAP to production. The application consists of:
- **Frontend:** Single-page vanilla JavaScript application (`KAZIPAP.html`)
- **Backend:** FastAPI Python application (`kazipap-backend/`)
- **Database:** SQLite (production-ready with WAL mode) or PostgreSQL

---

## Prerequisites

### System Requirements

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| CPU | 1 vCPU | 2+ vCPUs |
| RAM | 1 GB | 2+ GB |
| Storage | 5 GB | 20+ GB (for backups) |
| OS | Linux (Ubuntu 22.04+) | Ubuntu 24.04 LTS |

### Software Dependencies

| Software | Version | Purpose |
|----------|---------|---------|
| Python | 3.11+ | Backend runtime |
| Redis | 7+ | Distributed rate limiting (optional) |
| Nginx/Caddy | Latest | Reverse proxy, TLS termination |
| SQLite | 3.35+ | Database (built-in) |
| PostgreSQL | 15+ | Alternative database (optional) |

---

## Quick Start (Development)

```bash
# 1. Clone repository
git clone <repository-url>
cd KAZIPAP

# 2. Set up Python environment
cd kazipap-backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env with your values (see Configuration section)

# 5. Run development server
uvicorn main:app --reload --port 8000

# Frontend available at: http://localhost:8000/app
# API docs at: http://localhost:8000/docs
```

---

## Production Deployment

### 1. Server Preparation

```bash
# Update system
sudo apt update && sudo apt upgrade -y

# Install required packages
sudo apt install -y python3.11 python3.11-venv python3.11-dev \
    redis-server nginx certbot python3-certbot-nginx \
    git curl

# Create application user
sudo useradd -r -s /bin/bash -d /opt/kazipap kazipap
sudo mkdir -p /opt/kazipap
sudo chown kazipap:kazipap /opt/kazipap
```

### 2. Application Deployment

```bash
# Switch to app user
sudo -u kazipap -i

# Clone repository
cd /opt/kazipap
git clone <repository-url> .

# Set up Python environment
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r kazipap-backend/requirements.txt

# Copy environment file
cp .env.example .env
# Edit .env with production values (see Configuration)
```

### 3. Generate Production Secrets

```bash
# Generate JWT secret (32+ characters)
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# Output: paste into KAZIPAP_SECRET_KEY in .env

# Generate secure password for Redis (if using)
openssl rand -base64 32
```

### 4. Configure Environment

Edit `/opt/kazipap/.env`:

```bash
# Required
KAZIPAP_SECRET_KEY=your-32-char-secret-here
KAZIPAP_DEV_MODE=0
KAZIPAP_CORS_ORIGINS=https://yourdomain.com,https://www.yourdomain.com

# Database (SQLite default)
KAZIPAP_DB_PATH=/opt/kazipap/kazipap.db
KAZIPAP_FRONTEND_PATH=/opt/kazipap/KAZIPAP.html

# Token settings
KAZIPAP_TOKEN_MINUTES=30
KAZIPAP_REFRESH_DAYS=30

# Redis (for distributed rate limiting)
KAZIPAP_REDIS_URL=redis://localhost:6379/0

# Backup
KAZIPAP_BACKUP_DIR=/opt/kazipap/backups
KAZIPAP_BACKUP_RETENTION_DAYS=30

# Email (configure for production)
# SMTP_HOST=smtp.yourprovider.com
# SMTP_PORT=587
# SMTP_USER=noreply@yourdomain.com
# SMTP_PASSWORD=your-smtp-password
# SMTP_FROM=KAZIPAP <noreply@yourdomain.com>
```

### 5. Initialize Database

```bash
cd /opt/kazipap/kazipap-backend
python -c "
import os
os.environ['KAZIPAP_SECRET_KEY'] = 'your-secret-from-env'
os.environ['KAZIPAP_DEV_MODE'] = '0'
from db import init_db
init_db()
print('Database initialized successfully')
"
```

### 6. Configure Reverse Proxy (Caddy - Recommended)

**Install Caddy:**
```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install caddy
```

**Caddyfile (/etc/caddy/Caddyfile):**
```caddy
yourdomain.com {
    # Frontend
    root * /opt/kazipap
    file_server

    # API proxy
    handle_path /api/* {
        reverse_proxy localhost:8000
    }

    # SPA fallback
    handle {
        try_files {path} /app {path}/ /app/
        reverse_proxy localhost:8000
    }

    # Security headers
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains; preload"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "no-referrer"
    }

    # Compression
    encode gzip zstd

    # Logging
    log {
        output file /var/log/caddy/kazipap-access.log
        format json
    }
}
```

```bash
sudo systemctl enable caddy
sudo systemctl start caddy
```

### 7. Systemd Service

**Create `/etc/systemd/system/kazipap.service`:**
```ini
[Unit]
Description=KAZIPAP FastAPI Application
After=network.target redis-server.service
Requires=redis-server.service

[Service]
Type=exec
User=kazipap
Group=kazipap
WorkingDirectory=/opt/kazipap/kazipap-backend
Environment=PATH=/opt/kazipap/.venv/bin
EnvironmentFile=/opt/kazipap/.env
ExecStart=/opt/kazipap/.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --workers 4
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

# Security hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/kazipap /opt/kazipap/backups
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable kazipap
sudo systemctl start kazipap
sudo systemctl status kazipap
```

### 8. Configure Redis

```bash
# Edit Redis config for production
sudo nano /etc/redis/redis.conf

# Key settings:
# bind 127.0.0.1
# maxmemory 256mb
# maxmemory-policy allkeys-lru
# save 900 1
# save 300 10
# save 60 10000

sudo systemctl restart redis-server
sudo systemctl enable redis-server
```

### 9. Automated Backups

**Create backup script `/opt/kazipap/scripts/backup.sh`:**
```bash
#!/bin/bash
set -e

cd /opt/kazipap/kazipap-backend
source /opt/kazipap/.venv/bin/activate
export $(cat /opt/kazipap/.env | xargs)

python -c "
from backup import create_backup
path = create_backup()
print(f'Backup created: {path}')
"
```

```bash
chmod +x /opt/kazipap/scripts/backup.sh

# Add to crontab (run daily at 2 AM)
sudo -u kazipap crontab -e
# 0 2 * * * /opt/kazipap/scripts/backup.sh >> /opt/kazipap/logs/backup.log 2>&1
```

### 10. Log Rotation

**Create `/etc/logrotate.d/kazipap`:**
```
/opt/kazipap/logs/*.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 640 kazipap kazipap
}

/var/log/caddy/kazipap-*.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 640 root root
}
```

---

## Configuration Reference

### Required Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `KAZIPAP_SECRET_KEY` | JWT signing key (32+ chars) | `secrets.token_urlsafe(32)` |
| `KAZIPAP_DEV_MODE` | Enable dev features | `0` (production) |
| `KAZIPAP_CORS_ORIGINS` | Allowed origins | `https://app.example.com` |

### Optional Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `KAZIPAP_TOKEN_MINUTES` | 30 | Access token expiry |
| `KAZIPAP_REFRESH_DAYS` | 30 | Refresh token expiry |
| `KAZIPAP_DB_PATH` | `kazipap.db` | SQLite path |
| `KAZIPAP_FRONTEND_PATH` | `../KAZIPAP.html` | Frontend file |
| `KAZIPAP_REDIS_URL` | `redis://localhost:6379/0` | Redis connection |
| `KAZIPAP_BACKUP_DIR` | `./backups` | Backup directory |
| `KAZIPAP_BACKUP_RETENTION_DAYS` | 30 | Backup retention |

### SMTP (Email Verification)

```bash
SMTP_HOST=smtp.sendgrid.net
SMTP_PORT=587
SMTP_USER=apikey
SMTP_PASSWORD=your-sendgrid-api-key
SMTP_FROM=KAZIPAP <noreply@yourdomain.com>
```

### SMS (Africa's Talking)

```bash
AT_USERNAME=your-username
AT_API_KEY=your-api-key
AT_SENDER_ID=KAZIPAP
```

---

## Health Checks & Monitoring

### Health Endpoint
```bash
curl https://yourdomain.com/health
# {"status": "healthy"}
```

### Database Status
```bash
curl https://yourdomain.com/db-status
# {"database": "connected", "type": "SQLite"}
```

### System Info (Admin)
```bash
curl -H "Authorization: Bearer <token>" https://yourdomain.com/admin/system/info
```

### Key Metrics to Monitor

| Metric | Warning | Critical |
|--------|---------|----------|
| API Response Time (p95) | > 500ms | > 1s |
| Error Rate (5xx) | > 1% | > 5% |
| Disk Usage | > 70% | > 85% |
| Memory Usage | > 80% | > 90% |
| Backup Age | > 24h | > 48h |
| Failed Logins/min | > 10 | > 50 |

---

## Rollback Procedure

### Application Rollback

```bash
# 1. Stop service
sudo systemctl stop kazipap

# 2. Restore previous code
cd /opt/kazipap
git checkout <previous-tag>

# 3. Restart
sudo systemctl start kazipap
```

### Database Rollback (from Backup)

```bash
# 1. Stop application
sudo systemctl stop kazipap

# 2. Restore via API (requires admin token)
curl -X POST https://yourdomain.com/admin/backups/kazipap_backup_20261203_020000.db.gz/restore \
  -H "Authorization: Bearer <admin-token>"

# 3. Restart application
sudo systemctl start kazipap
```

### Configuration Rollback

```bash
# Restore previous .env
cp /opt/kazipap/.env.backup /opt/kazipap/.env
sudo systemctl restart kazipap
```

---

## Troubleshooting

### Common Issues

| Symptom | Cause | Solution |
|---------|-------|----------|
| 500 on `/auth/login` | `KAZIPAP_SECRET_KEY` not set | Set in `.env` |
| 401 after login | Token expired | Check clock sync, token expiry |
| CORS errors | Origin not in `KAZIPAP_CORS_ORIGINS` | Add domain to env |
| Rate limited | Too many requests | Check Redis, increase limits |
| Backup fails | Disk space / permissions | Check disk, backup dir ownership |
| Database locked | Multiple processes | Use single worker, WAL mode |

### Logs

```bash
# Application logs
sudo journalctl -u kazipap -f

# Caddy logs
sudo journalctl -u caddy -f

# Redis logs
sudo journalctl -u redis-server -f

# Backup logs
tail -f /opt/kazipap/logs/backup.log
```

### Debug Mode

```bash
# Enable debug logging temporarily
export KAZIPAP_DEV_MODE=1
sudo systemctl restart kazipap
```

---

## Scaling Considerations

### Horizontal Scaling (Multiple Workers)

1. **Redis Required** - For shared rate limiting and session state
2. **Database** - Migrate to PostgreSQL with connection pooling
3. **File Storage** - Use S3-compatible storage for photos
4. **Load Balancer** - Nginx/Caddy upstream with health checks

### Database Migration (SQLite → PostgreSQL)

```bash
# 1. Install PostgreSQL
sudo apt install postgresql-15 postgresql-client-15

# 2. Create database/user
sudo -u postgres psql -c "CREATE DATABASE kazipap;"
sudo -u postgres psql -c "CREATE USER kazipap WITH ENCRYPTED PASSWORD 'secure-pass';"
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE kazipap TO kazipap;"

# 3. Migrate data (use pgloader or custom script)
# 4. Update .env: KAZIPAP_DB_URL=postgresql://kazipap:pass@localhost/kazipap
# 5. Modify db.py to use psycopg2
```

---

## Security Checklist (Pre-Launch)

- [ ] `KAZIPAP_SECRET_KEY` is 32+ random characters
- [ ] `KAZIPAP_DEV_MODE=0`
- [ ] HTTPS enforced via Caddy/Let's Encrypt
- [ ] `KAZIPAP_CORS_ORIGINS` set to production domain only
- [ ] Redis configured and accessible
- [ ] SMTP configured for email verification
- [ ] Backup schedule tested and verified
- [ ] Restore procedure tested
- [ ] Rate limiting headers present on API responses
- [ ] Security headers present (CSP, HSTS, etc.)
- [ ] Admin accounts have 2FA enabled
- [ ] Default passwords changed
- [ ] Log aggregation configured
- [ ] Monitoring alerts configured

---

## Support & Maintenance

### Regular Tasks

| Frequency | Task |
|-----------|------|
| Daily | Verify backup completion |
| Weekly | Check disk space, review error logs |
| Monthly | Update dependencies, review security advisories |
| Quarterly | Rotate `KAZIPAP_SECRET_KEY`, rotate JWT keys |
| Annually | Penetration test, compliance review |

### Upgrade Procedure

```bash
# 1. Backup
/opt/kazipap/scripts/backup.sh

# 2. Pull changes
cd /opt/kazipap && git pull origin main

# 3. Update dependencies
source .venv/bin/activate
pip install -r kazipap-backend/requirements.txt

# 4. Run migrations (automatic on startup)

# 5. Restart
sudo systemctl restart kazipap

# 6. Verify
curl https://yourdomain.com/health
```

---

## Support Contacts

| Issue | Contact |
|-------|---------|
| Deployment | devops@kazipap.local |
| Security | security@kazipap.local |
| Application | support@kazipap.local |

---

*End of Deployment Guide*
