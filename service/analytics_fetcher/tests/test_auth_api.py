"""Sign-up, login and logout through the real API and a real Postgres."""

import importlib
import uuid

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

# Explicit values win over a local .env, which may point at a real database.
SETTINGS = {
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_NAME": "test_db",
    "DB_USER": "test_user",
    "DB_PASS": "test_pass",  # nosec B105
    "SECURITY_JWT_SECRET": "test-secret",  # nosec B105
}
PASSWORD = "correct horse"  # nosec B105
NEW_PASSWORD = "another horse"  # nosec B105


@pytest.fixture(scope="module")
def main():
    import os

    with pytest.MonkeyPatch.context() as env:
        for name, value in SETTINGS.items():
            env.setenv(name, os.environ.get(name, value))
        env.setenv("SECURITY_ENCRYPTION_KEY", Fernet.generate_key().decode())
        env.setenv("SECURITY_RATE_LIMIT_REQUESTS", "1000")
        yield importlib.import_module("..analytics_fetcher.main", __package__)


@pytest.fixture
def client(main):
    return TestClient(main.app, raise_server_exceptions=False)


def register(client, **extra):
    name = f"user-{uuid.uuid4().hex}"
    body = {"username": name, "email": f"{name}@example.com"}
    response = client.post(
        "/auth/register", json={**body, "password": PASSWORD, **extra}
    )
    return name, response


def login(client, name, password=PASSWORD):
    return client.post(
        "/auth/login", json={"username": name, "password": password}
    )


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_sign_up_cannot_grant_admin(client, main):
    name, response = register(client, is_admin=True)

    assert response.status_code == 200
    assert response.json()["is_admin"] is False
    assert not main.db_service.get_user_by_username(name).is_admin


def test_profile_update_cannot_grant_admin(client, main):
    name, _ = register(client)
    headers = bearer(login(client, name))
    email = f"new-{name}@example.com"

    response = client.put(
        "/users/me", headers=headers, json={"is_admin": True, "email": email}
    )

    user = main.db_service.get_user_by_username(name)
    assert response.status_code == 200
    assert user.email == email
    assert not user.is_admin


def test_login_needs_the_right_password(client):
    name, _ = register(client)

    assert login(client, name, "wrong").status_code == 401
    assert login(client, name).status_code == 200


def test_password_change_replaces_the_old_password(client):
    name, _ = register(client)
    headers = bearer(login(client, name))

    client.put("/users/me", headers=headers, json={"password": NEW_PASSWORD})

    assert login(client, name).status_code == 401
    assert login(client, name, NEW_PASSWORD).status_code == 200


def test_logout_ends_the_session(client):
    name, _ = register(client)
    headers = bearer(login(client, name))
    assert client.get("/users/me", headers=headers).status_code == 200

    assert client.post("/auth/logout", headers=headers).status_code == 200

    assert client.get("/users/me", headers=headers).status_code == 401


def test_disabled_account_loses_access_at_once(client, main):
    name, _ = register(client)
    headers = bearer(login(client, name))
    user = main.db_service.get_user_by_username(name)

    main.db_service.update_user(user.id, is_active=False)

    assert client.get("/users/me", headers=headers).status_code == 401


def test_error_reports_do_not_contain_credentials(client, main, monkeypatch):
    extras = []

    class Scope:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def set_tag(self, *_):
            pass

        def set_extra(self, _, value):
            extras.append(str(value))

    monkeypatch.setattr(main.settings, "enable_error_tracking", True)
    monkeypatch.setattr(main.sentry_sdk, "new_scope", Scope)
    monkeypatch.setattr(
        main.sentry_sdk, "capture_message", lambda *_, **__: None
    )

    client.get("/users/me", headers={"Authorization": "Bearer s3cret-token"})

    assert extras
    assert "s3cret-token" not in " ".join(extras)
