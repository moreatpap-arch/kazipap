import itertools
import os
import sys
from pathlib import Path

os.environ["KAZIPAP_SECRET_KEY"] = "test-secret-key"
os.environ["KAZIPAP_DEV_MODE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

import db as dbmod
import security
from main import app

_phone_counter = itertools.count(1)


def next_phone():
    return f"0712{next(_phone_counter):06d}"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "kazipap_test.db"
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    security.reset_rate_limits()
    yield path


@pytest.fixture
def client(fresh_db):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def founder(client):
    email = "founder@kazipap.test"
    password = "FounderPass123"
    with dbmod.transaction() as conn:
        conn.execute(
            """INSERT INTO users (email, phone, role, password_hash, name, created_at)
               VALUES (?, NULL, 'founder', ?, 'Test Founder', ?)""",
            (email, security.hash_password(password), dbmod.iso()),
        )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"headers": {"Authorization": f"Bearer {response.json()['access_token']}"}, "body": response.json()}


@pytest.fixture
def staff(client):
    email = "staff@kazipap.test"
    password = "StaffPass123"
    with dbmod.transaction() as conn:
        conn.execute(
            """INSERT INTO users (email, phone, role, password_hash, name, created_at)
               VALUES (?, NULL, 'staff', ?, 'Test Staff', ?)""",
            (email, security.hash_password(password), dbmod.iso()),
        )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"headers": {"Authorization": f"Bearer {response.json()['access_token']}"}}


def auth(token):
    return {"Authorization": f"Bearer {token}"}
