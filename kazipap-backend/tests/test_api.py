import itertools
import sqlite3
from datetime import date, timedelta

import pytest
import db as dbmod
import backup as backupmod
from main import _InlineScriptCollector
from conftest import auth, next_phone

_id_counter = itertools.count(1000000)


def worker_payload(phone, **overrides):
    unique = next(_id_counter)
    payload = {
        "name": "Ann Wairimu",
        "idNo": str(unique),
        "dob": "1995-06-01",
        "gender": "Female",
        "phone": phone,
        "alt": "",
        "langs": "English, Swahili",
        "edu": "Secondary",
        "ward": "Chuka Ward",
        "landmark": "",
        "elder": "Elder One",
        "elderPhone": next_phone(),
        "roles": ["househelp", "cleaner"],
        "eng": ["daily"],
        "skills": "Cleaning and laundry",
        "years": 3,
        "pastWork": "",
        "pastEmployer": "",
        "pastEmployerPhone": "",
        "lic": [],
        "pay": 700,
        "avail": "Mon to Sat",
        "refs": [
            {"name": "Ref One", "rel": "Neighbour", "phone": next_phone(), "village": "Chuka"},
            {"name": "Ref Two", "rel": "Employer", "phone": next_phone(), "village": "Chuka"},
        ],
        "photo": None,
        "idPhoto": None,
        "consent": True,
        "sign": "Ann Wairimu",
        "password": "WorkerPass123",
        "email": None,
    }
    payload.update(overrides)
    return payload


def employer_payload(phone, **overrides):
    payload = {
        "type": "Business",
        "name": "Acme Holdings Ltd",
        "idno": "P000000000A",
        "contact": "Boss Mwangi",
        "phone": phone,
        "email": f"employer{next(_id_counter)}@test.local",
        "address": "Chuka town",
        "pin": "",
        "password": "EmployerPass123",
        "roles": ["househelp", "cleaner"],
        "engage": "Both",
        "agree": True,
        "sign": "Boss Mwangi",
    }
    payload.update(overrides)
    return payload


def request_payload(**overrides):
    payload = {
        "roleId": "cleaner",
        "service": "Job-based labour",
        "skilledN": 0,
        "unskilledN": 1,
        "location": "Chuka site",
        "start": date.today().isoformat(),
        "duration": "2 days",
        "unit": "day",
        "pay": 1000,
        "notes": "",
    }
    payload.update(overrides)
    return payload


def monday():
    today = date.today()
    return (today - timedelta(days=today.weekday())).isoformat()


def register_worker(client, **overrides):
    phone = overrides.pop("phone", None) or next_phone()
    payload = worker_payload(phone, **overrides)
    response = client.post("/workers/register", json=payload)
    assert response.status_code == 201, response.text
    return {"phone": phone, "password": payload["password"], "id": response.json()["worker_id"]}


def verify_worker(client, founder_headers, worker_id):
    for index in (0, 1):
        response = client.patch(
            f"/workers/{worker_id}/referees/{index}",
            json={"called": "Y"},
            headers=founder_headers,
        )
        assert response.status_code == 200, response.text
    response = client.patch(
        f"/workers/{worker_id}/status", json={"status": "verified"}, headers=founder_headers
    )
    assert response.status_code == 200, response.text


def login(client, contact, password):
    response = client.post("/auth/login", json={contact[0]: contact[1], "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def test_health_and_spa(client):
    assert client.get("/").status_code == 200
    assert client.get("/health").json() == {"status": "healthy"}
    assert client.get("/db-status").json()["database"] == "connected"
    spa = client.get("/app")
    assert spa.status_code == 200
    assert "text/html" in spa.headers["content-type"]
    assert "Content-Security-Policy" in spa.headers


def test_backup_path_rejects_traversal_and_symlink_escape(tmp_path, monkeypatch):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    monkeypatch.setattr(backupmod, "BACKUP_DIR", backup_dir)

    safe_name = "kazipap_backup_20261204_120000.db.gz"
    assert backupmod.resolve_backup_path(safe_name) == backup_dir.resolve() / safe_name
    for name in ("../outside.db", "kazipap_backup_20261204_120000.db/..", "other.db"):
        with pytest.raises(ValueError):
            backupmod.resolve_backup_path(name)

    outside = tmp_path / "outside.db"
    outside.write_text("sensitive", encoding="utf-8")
    link = backup_dir / safe_name
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    with pytest.raises(ValueError):
        backupmod.resolve_backup_path(safe_name)


def test_inline_script_collector_handles_multiline_end_tags_and_skips_external():
    parser = _InlineScriptCollector()
    parser.feed('<script>const x = "ok";</script>\n<script src="app.js"></script>\n<script>y();</script\n >')
    assert parser.scripts == ['const x = "ok";', "y();"]


def test_worker_registration_login_and_state(client):
    worker = register_worker(client)
    token = login(client, ("phone", worker["phone"]), worker["password"])

    me = client.get("/workers/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["id"] == worker["id"]
    assert me.json()["status"] == "submitted"
    assert me.json()["refs"][0]["phone"]

    state = client.get("/state", headers=auth(token)).json()
    assert state["db"]["session"] == worker["id"]
    assert state["db"]["workers"][0]["id"] == worker["id"]
    assert len(state["db"]["users"]) == 1
    assert "password_hash" not in str(state)

    again = client.get("/state", headers=auth(token)).json()
    assert again["db"]["session"] == worker["id"]


def test_worker_registration_validation(client):
    assert client.post("/workers/register", json=worker_payload("12345")).status_code == 422
    assert (
        client.post(
            "/workers/register", json=worker_payload(next_phone(), dob="2012-01-01")
        ).status_code
        == 422
    )
    assert (
        client.post("/workers/register", json=worker_payload(next_phone(), consent=False)).status_code
        == 422
    )
    assert (
        client.post("/workers/register", json=worker_payload(next_phone(), idNo="12")).status_code
        == 422
    )
    same_ref = next_phone()
    bad_refs = [
        {"name": "A", "rel": "Friend", "phone": same_ref, "village": "Chuka"},
        {"name": "B", "rel": "Friend", "phone": same_ref, "village": "Chuka"},
    ]
    assert (
        client.post("/workers/register", json=worker_payload(next_phone(), refs=bad_refs)).status_code
        == 422
    )


def test_duplicate_registration_is_rejected(client):
    worker = register_worker(client)
    payload = worker_payload(worker["phone"])
    payload["idNo"] = str(next(_id_counter))
    assert client.post("/workers/register", json=payload).status_code == 409


def test_authentication_and_role_enforcement(client):
    assert client.get("/state").status_code == 401
    assert client.get("/users").status_code == 401

    worker = register_worker(client)
    token = login(client, ("phone", worker["phone"]), worker["password"])
    assert client.get("/users", headers=auth(token)).status_code == 403
    assert client.get("/workers", headers=auth(token)).status_code == 403
    assert client.get("/invoices", headers=auth(token)).status_code == 200
    assert client.patch(
        f"/workers/{worker['id']}/status", json={"status": "verified"}, headers=auth(token)
    ).status_code == 403
    assert client.get("/auth/me", headers=auth(token)).status_code == 200

    bad = client.post("/auth/login", json={"email": "nobody@test.local", "password": "wrong"})
    assert bad.status_code == 401
    injected = client.post(
        "/auth/login", json={"email": "' OR 1=1 --", "password": "anything"}
    )
    assert injected.status_code == 422


def test_founder_and_staff_user_list(client, founder, staff):
    worker = register_worker(client)
    result = client.get("/users", headers=founder["headers"])
    assert result.status_code == 200
    phones = [row["phone"] for row in result.json() if row.get("phone")]
    assert worker["phone"] in phones
    assert all("password_hash" not in row for row in result.json())
    assert client.get("/users", headers=staff["headers"]).status_code == 200


def test_full_employer_worker_invoice_payout_workflow(client, founder):
    fh = founder["headers"]
    worker = register_worker(client)
    verify_worker(client, fh, worker["id"])

    employer_phone = next_phone()
    employer = client.post("/employers/register", json=employer_payload(employer_phone))
    assert employer.status_code == 201, employer.text
    employer_id = employer.json()["employer_id"]
    employer_token = login(client, ("phone", employer_phone), "EmployerPass123")

    pending = client.post("/requests", json=request_payload(), headers=auth(employer_token))
    assert pending.status_code == 403

    approved = client.patch(
        f"/employers/{employer_id}/status", json={"status": "approved"}, headers=fh
    )
    assert approved.status_code == 200

    created = client.post("/requests", json=request_payload(), headers=auth(employer_token))
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    assert created.json()["status"] == "open"

    assigned = client.post(
        f"/requests/{request_id}/assignments",
        json={"workerId": worker["id"], "rate": 1000},
        headers=fh,
    )
    assert assigned.status_code == 201, assigned.text

    worker_token = login(client, ("phone", worker["phone"]), worker["password"])
    worker_state = client.get("/state", headers=auth(worker_token)).json()
    assert worker_state["db"]["requests"][0]["assigned"][0]["status"] == "offered"

    accepted = client.patch(
        f"/requests/offers/{request_id}",
        json={"action": "accepted"},
        headers=auth(worker_token),
    )
    assert accepted.status_code == 200, accepted.text

    week = monday()
    attendance = client.put(
        f"/attendance/{request_id}/{worker['id']}/{week}",
        json={"days": [True, True, False, False, False, False]},
        headers=auth(employer_token),
    )
    assert attendance.status_code == 200, attendance.text
    confirmed = client.post(
        f"/attendance/{request_id}/{worker['id']}/{week}/confirm", headers=auth(employer_token)
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["confirmed"] is True
    locked = client.put(
        f"/attendance/{request_id}/{worker['id']}/{week}",
        json={"days": [True, False, False, False, False, False]},
        headers=auth(employer_token),
    )
    assert locked.status_code == 409

    invoice = client.post(
        "/invoices", json={"requestId": request_id, "week": week}, headers=fh
    )
    assert invoice.status_code == 201, invoice.text
    body = invoice.json()
    invoice_id = body["id"]
    assert body["labour"] == 2000
    assert body["commission"] == 200
    assert body["lines"][0]["days"] == 2

    duplicate = client.post(
        "/invoices", json={"requestId": request_id, "week": week}, headers=fh
    )
    assert duplicate.status_code == 409

    early_payout = client.post(
        f"/payouts/{invoice_id}/{worker['id']}",
        json={"code": "POUT12345"},
        headers=fh,
    )
    assert early_payout.status_code == 409

    bad_code = client.post(
        f"/invoices/{invoice_id}/payments",
        json={"amount": 2000, "code": "BAD"},
        headers=fh,
    )
    assert bad_code.status_code == 422
    over = client.post(
        f"/invoices/{invoice_id}/payments",
        json={"amount": 999999, "code": "SJK4X9Y2PQ"},
        headers=fh,
    )
    assert over.status_code == 422
    paid = client.post(
        f"/invoices/{invoice_id}/payments",
        json={"amount": 2000, "code": "SJK4X9Y2PQ"},
        headers=fh,
    )
    assert paid.status_code == 201, paid.text

    payout = client.post(
        f"/payouts/{invoice_id}/{worker['id']}",
        json={"code": "POUT12345"},
        headers=fh,
    )
    assert payout.status_code == 201, payout.text
    again = client.post(
        f"/payouts/{invoice_id}/{worker['id']}",
        json={"code": "POUT99999"},
        headers=fh,
    )
    assert again.status_code == 409

    worker_state = client.get("/state", headers=auth(worker_token)).json()
    assert worker_state["db"]["payouts"][f"{invoice_id}|{worker['id']}"]["code"] == "POUT12345"
    worker_invoice = worker_state["db"]["invoices"][0]
    assert worker_invoice["commission"] == 0
    assert worker_invoice["labour"] == 2000

    employer_state = client.get("/state", headers=auth(employer_token)).json()
    employer_invoice = employer_state["db"]["invoices"][0]
    assert employer_invoice["commission"] == 200
    assert employer_invoice["payments"][0]["amount"] == 2000

    reports = client.get("/admin/reports", headers=fh)
    assert reports.status_code == 200
    assert reports.json()["placements"] == 1


def test_employer_isolation_and_privilege_checks(client, founder):
    fh = founder["headers"]
    phone_a, phone_b = next_phone(), next_phone()
    a = client.post("/employers/register", json=employer_payload(phone_a)).json()
    b = client.post("/employers/register", json=employer_payload(phone_b)).json()
    for employer_id in (a["employer_id"], b["employer_id"]):
        assert (
            client.patch(
                f"/employers/{employer_id}/status", json={"status": "approved"}, headers=fh
            ).status_code
            == 200
        )
    token_a = login(client, ("phone", phone_a), "EmployerPass123")
    token_b = login(client, ("phone", phone_b), "EmployerPass123")

    req_a = client.post("/requests", json=request_payload(), headers=auth(token_a)).json()
    req_b = client.post(
        "/requests", json=request_payload(location="Other site"), headers=auth(token_b)
    ).json()

    assert client.get(f"/requests/{req_a['id']}", headers=auth(token_b)).status_code == 403
    state_a = client.get("/state", headers=auth(token_a)).json()
    assert [row["id"] for row in state_a["db"]["requests"]] == [req_a["id"]]

    worker = register_worker(client)
    worker_token = login(client, ("phone", worker["phone"]), worker["password"])
    assert client.get("/workers", headers=auth(worker_token)).status_code == 403
    assert client.post("/invoices", json={"requestId": req_a["id"], "week": monday()}, headers=auth(token_a)).status_code == 403
    assert client.patch(f"/employers/{a['employer_id']}/status", json={"status": "approved"}, headers=auth(token_a)).status_code == 403


def test_phone_otp_login(client):
    worker = register_worker(client, password=None)
    requested = client.post("/auth/otp/request", json={"phone": worker["phone"]})
    assert requested.status_code == 200, requested.text
    dev_code = requested.json()["dev_code"]
    assert len(dev_code) == 6

    wrong = client.post(
        "/auth/otp/verify", json={"phone": worker["phone"], "code": "000000" if dev_code != "000000" else "111111"}
    )
    assert wrong.status_code == 401

    verified = client.post(
        "/auth/otp/verify", json={"phone": worker["phone"], "code": dev_code}
    )
    assert verified.status_code == 200, verified.text
    token = verified.json()["access_token"]
    assert client.get("/state", headers=auth(token)).status_code == 200

    unknown = client.post("/auth/otp/request", json={"phone": next_phone()})
    assert unknown.status_code == 404


def test_logout_and_password_change_revoke_tokens(client):
    worker = register_worker(client)
    token = login(client, ("phone", worker["phone"]), worker["password"])
    assert client.get("/auth/me", headers=auth(token)).status_code == 200
    assert client.post("/auth/logout", headers=auth(token)).status_code == 204
    assert client.get("/auth/me", headers=auth(token)).status_code == 401

    token = login(client, ("phone", worker["phone"]), worker["password"])
    changed = client.put(
        "/auth/password",
        json={"current_password": worker["password"], "new_password": "NewWorkerPass9"},
        headers=auth(token),
    )
    assert changed.status_code == 204
    assert client.get("/auth/me", headers=auth(token)).status_code == 401
    assert (
        client.post(
            "/auth/login", json={"phone": worker["phone"], "password": worker["password"]}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/auth/login", json={"phone": worker["phone"], "password": "NewWorkerPass9"}
        ).status_code
        == 200
    )


def test_contact_message_and_admin_views(client, founder):
    response = client.post(
        "/contact",
        json={"name": "Jane Doe", "phone": next_phone(), "msg": "Please call me about work."},
    )
    assert response.status_code == 201
    messages = client.get("/admin/contact", headers=founder["headers"])
    assert messages.status_code == 200
    assert messages.json()[0]["name"] == "Jane Doe"
    assert client.get("/admin/log", headers=founder["headers"]).status_code == 200
    assert client.get("/admin/messages", headers=founder["headers"]).status_code == 200


def test_role_catalogue_and_settings(client, founder):
    fh = founder["headers"]
    created = client.post(
        "/roles", json={"n": "Test Role", "g": 0, "sk": 1, "d": "Testing"}, headers=fh
    )
    assert created.status_code == 201
    role_id = created.json()["id"]
    assert client.patch(f"/roles/{role_id}", json={"n": "Renamed Role"}, headers=fh).json()["n"] == "Renamed Role"
    assert client.patch(f"/roles/{role_id}/hide", json={"hide": True}, headers=fh).json()["hide"] is True
    assert client.get("/roles").status_code == 200

    settings = client.put(
        "/settings",
        json={"email": "hello@kazipap.test", "maps": "https://maps.example/office"},
        headers=fh,
    )
    assert settings.status_code == 200
    public = client.get("/settings").json()
    assert public["email"] == "hello@kazipap.test"
    assert client.put("/settings", json={"maps": "not-a-link"}, headers=fh).status_code == 422


def test_legacy_users_endpoint(client, founder):
    created = client.post(
        "/users",
        json={"email": "legacy@test.local", "password": "LegacyPass123", "role": "worker"},
    )
    assert created.status_code == 201
    assert "password_hash" not in created.json()
    listed = client.get("/users", headers=founder["headers"]).json()
    assert any(row["email"] == "legacy@test.local" for row in listed)


def test_init_db_preserves_existing_rows(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE,
            phone TEXT UNIQUE,
            role TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute("INSERT INTO users (email, role) VALUES ('old@example.com', 'worker')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(dbmod, "DB_PATH", path)
    dbmod.init_db()

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM users WHERE email = 'old@example.com'").fetchone()
    assert row is not None
    columns = {item[1] for item in conn.execute("PRAGMA table_info(users)").fetchall()}
    assert {"password_hash", "name", "is_active", "token_version", "employer_id"} <= columns
    assert conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 24
    conn.close()


def test_cors_preflight(client):
    response = client.options(
        "/state",
        headers={
            "Origin": "http://localhost:8000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8000"


def test_refresh_token_rotation(client):
    """Test that refresh tokens rotate and old ones are invalidated."""
    worker = register_worker(client)
    login_resp = client.post("/auth/login", json={"phone": worker["phone"], "password": worker["password"]})
    assert login_resp.status_code == 200
    data = login_resp.json()
    access_token = data["access_token"]
    refresh_token = data["refresh_token"]

    # Use access token
    assert client.get("/auth/me", headers=auth(access_token)).status_code == 200

    # Refresh token
    refresh_resp = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 200
    new_data = refresh_resp.json()
    new_access = new_data["access_token"]
    new_refresh = new_data["refresh_token"]

    # Old refresh token should be invalid
    old_refresh_resp = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert old_refresh_resp.status_code == 401

    # New refresh token should work
    refresh_resp2 = client.post("/auth/refresh", json={"refresh_token": new_refresh})
    assert refresh_resp2.status_code == 200

    # New access token should work
    assert client.get("/auth/me", headers=auth(new_access)).status_code == 200


def test_password_change_revokes_refresh_tokens(client):
    """Test that password change revokes all refresh tokens."""
    worker = register_worker(client)
    login_resp = client.post("/auth/login", json={"phone": worker["phone"], "password": worker["password"]})
    data = login_resp.json()
    refresh_token = data["refresh_token"]

    # Change password
    access_token = data["access_token"]
    changed = client.put(
        "/auth/password",
        json={"current_password": worker["password"], "new_password": "NewWorkerPass9"},
        headers=auth(access_token),
    )
    assert changed.status_code == 204

    # Old refresh token should be invalid
    refresh_resp = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 401

    # Login with new password should work
    new_login = client.post("/auth/login", json={"phone": worker["phone"], "password": "NewWorkerPass9"})
    assert new_login.status_code == 200


def test_logout_revokes_refresh_tokens(client):
    """Test that logout revokes all refresh tokens."""
    worker = register_worker(client)
    login_resp = client.post("/auth/login", json={"phone": worker["phone"], "password": worker["password"]})
    data = login_resp.json()
    refresh_token = data["refresh_token"]

    # Logout
    access_token = data["access_token"]
    assert client.post("/auth/logout", headers=auth(access_token)).status_code == 204

    # Old refresh token should be invalid
    refresh_resp = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 401


def test_failed_login_lockout(client):
    """Test that repeated failed logins trigger lockout."""
    worker = register_worker(client)
    phone = worker["phone"]
    wrong_password = "WrongPassword123"

    # Make 5 failed attempts (MAX_LOGIN_ATTEMPTS)
    for i in range(5):
        resp = client.post("/auth/login", json={"phone": phone, "password": wrong_password})
        assert resp.status_code == 401

    # 6th attempt should be locked out
    resp = client.post("/auth/login", json={"phone": phone, "password": wrong_password})
    assert resp.status_code == 429
    assert "minutes" in resp.json()["detail"].lower()

    # Correct password should also be locked out
    resp = client.post("/auth/login", json={"phone": phone, "password": worker["password"]})
    assert resp.status_code == 429


def test_otp_failed_attempts_lockout(client):
    """Test that repeated failed OTP attempts trigger lockout."""
    worker = register_worker(client, password=None)
    phone = worker["phone"]

    # Request OTP
    client.post("/auth/otp/request", json={"phone": phone})

    # Make 5 failed OTP attempts
    for i in range(5):
        resp = client.post("/auth/otp/verify", json={"phone": phone, "code": "000000"})
        assert resp.status_code == 401

    # 6th attempt should be locked out
    resp = client.post("/auth/otp/verify", json={"phone": phone, "code": "000000"})
    assert resp.status_code == 429


def test_2fa_enrollment_and_verification(client, founder):
    """Test 2FA enrollment and verification for founder."""
    fh = founder["headers"]

    # Enroll in 2FA
    enroll = client.post("/auth/2fa/enroll", headers=fh)
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    assert secret is not None

    # Status should show enrolled but not verified
    status = client.get("/auth/2fa/status", headers=fh)
    assert status.json()["enrolled"] is True
    assert status.json()["enabled"] is False

    # Generate a valid TOTP token
    import time
    import hmac
    import hashlib
    import base64

    def generate_totp(secret):
        key = base64.b32decode(secret.upper())
        counter = int(time.time()) // 30
        c_bytes = counter.to_bytes(8, "big")
        hmac_hash = hmac.new(key, c_bytes, hashlib.sha1).digest()
        offset = hmac_hash[-1] & 0x0F
        code = ((hmac_hash[offset] & 0x7F) << 24 |
                (hmac_hash[offset + 1] & 0xFF) << 16 |
                (hmac_hash[offset + 2] & 0xFF) << 8 |
                (hmac_hash[offset + 3] & 0xFF)) % 1000000
        return f"{code:06d}"

    token = generate_totp(secret)

    # Verify TOTP to enable 2FA
    verify = client.post("/auth/2fa/verify", json={"token": token}, headers=fh)
    assert verify.status_code == 200

    # Status should show enabled
    status = client.get("/auth/2fa/status", headers=fh)
    assert status.json()["enabled"] is True

    # Disable 2FA
    token2 = generate_totp(secret)
    disable = client.post("/auth/2fa/disable", json={"token": token2}, headers=fh)
    assert disable.status_code == 200

    # Status should show not enrolled
    status = client.get("/auth/2fa/status", headers=fh)
    assert status.json()["enrolled"] is False


def test_email_verification_flow(client):
    """Test email verification request and confirm."""
    worker = register_worker(client, email="testverify@example.com")
    phone = worker["phone"]

    # Request email verification
    resp = client.post("/auth/email/verify/request", json={"email": "testverify@example.com"})
    assert resp.status_code == 200
    assert "sent" in resp.json()

    # In dev mode, we get the token
    dev_token = resp.json().get("dev_token")
    if dev_token:
        # Confirm with dev token
        confirm = client.post("/auth/email/verify/confirm", json={"token": dev_token})
        assert confirm.status_code == 200
        assert confirm.json()["verified"] is True


def test_session_management(client):
    """Test listing and revoking sessions (refresh tokens)."""
    worker = register_worker(client)
    login_resp = client.post("/auth/login", json={"phone": worker["phone"], "password": worker["password"]})
    data = login_resp.json()
    access_token = data["access_token"]
    refresh_token = data["refresh_token"]

    # List sessions (refresh tokens)
    sessions = client.get("/auth/sessions", headers=auth(access_token))
    assert sessions.status_code == 200
    session_list = sessions.json()["sessions"]
    assert len(session_list) >= 1

    session_id = session_list[0]["id"]

    # Revoke specific session (refresh token)
    revoke = client.delete(f"/auth/sessions/{session_id}", headers=auth(access_token))
    assert revoke.status_code == 200

    # List sessions again - should have one fewer
    sessions2 = client.get("/auth/sessions", headers=auth(access_token))
    assert len(sessions2.json()["sessions"]) == len(session_list) - 1

    # Revoke all sessions (refresh tokens)
    revoke_all = client.delete("/auth/sessions", headers=auth(access_token))
    assert revoke_all.status_code == 200

    # Refresh token should now be invalid
    refresh_resp = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 401

    # Access token should still work (stateless JWT)
    assert client.get("/auth/me", headers=auth(access_token)).status_code == 200
