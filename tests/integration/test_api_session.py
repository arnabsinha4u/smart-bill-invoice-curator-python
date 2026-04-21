from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.security import create_password_hash

TestClientFactory = Callable[..., AbstractContextManager[TestClient]]


class FakeAuth0Client:
    async def authorize_access_token(self, request: object) -> dict[str, object]:
        return {
            "userinfo": {
                "sub": "auth0|finance-ops",
                "name": "Finance Ops",
                "email": "finance@example.com",
            }
        }

    async def userinfo(self, token: dict[str, object]) -> dict[str, str]:
        return token["userinfo"]  # type: ignore[return-value]


def test_session_status_defaults_to_unconfigured(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.get("/api/session")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert response.json() == {
        "configured": False,
        "authenticated": False,
        "protection": {"database": False, "extraction": False},
        "provider": "legacy",
        "subject": None,
        "displayName": None,
        "email": None,
        "username": None,
    }


def test_legacy_session_login_and_logout_cycle(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory(
        APP_USERNAME="finance",
        APP_PASSWORD_HASH=create_password_hash("secret-pass"),
        APP_SESSION_SECRET="x" * 32,
    ) as client:
        login = client.post(
            "/api/session",
            headers=origin_headers,
            json={"username": "finance", "password": "secret-pass"},
        )
        status_after_login = client.get("/api/session")
        logout = client.delete("/api/session", headers=origin_headers)

    assert login.status_code == 200
    assert login.json()["authenticated"] is True
    assert login.json()["provider"] == "legacy"
    assert "sbic_session=" in login.headers["set-cookie"]
    assert status_after_login.json()["authenticated"] is True
    assert logout.status_code == 200
    assert logout.json()["authenticated"] is False


def test_auth0_session_callback_and_logout_cycle(
    client_factory: TestClientFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "create_auth0_client", lambda: FakeAuth0Client())

    with client_factory(
        AUTH_MODE="auth0",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        callback = client.get("/auth/callback", follow_redirects=False)
        status_after_login = client.get("/api/session")
        logout = client.get("/auth/logout", follow_redirects=False)
        status_after_logout = client.get("/api/session")

    assert callback.status_code == 303
    assert callback.headers["location"] == "/dashboard"
    assert status_after_login.status_code == 200
    assert status_after_login.json()["authenticated"] is True
    assert status_after_login.json()["provider"] == "auth0"
    assert status_after_login.json()["subject"] == "auth0|finance-ops"
    assert status_after_login.json()["displayName"] == "Finance Ops"
    assert status_after_login.json()["email"] == "finance@example.com"
    assert status_after_login.json()["username"] == "Finance Ops"
    assert logout.status_code == 303
    assert "tenant.example.auth0.com/v2/logout" in logout.headers["location"]
    assert status_after_logout.json()["authenticated"] is False
    assert status_after_logout.json()["provider"] == "auth0"


def test_session_login_rejects_cross_origin_requests(client_factory: TestClientFactory) -> None:
    with client_factory(
        APP_USERNAME="finance",
        APP_PASSWORD_HASH=create_password_hash("secret-pass"),
        APP_SESSION_SECRET="x" * 32,
    ) as client:
        response = client.post(
            "/api/session",
            headers={"origin": "https://evil.example"},
            json={"username": "finance", "password": "secret-pass"},
        )

    assert response.status_code == 403
    assert response.json()["code"] == "origin_forbidden"


def test_session_login_rate_limits_after_eight_attempts(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory(
        APP_USERNAME="finance",
        APP_PASSWORD_HASH=create_password_hash("secret-pass"),
        APP_SESSION_SECRET="x" * 32,
    ) as client:
        for _ in range(8):
            response = client.post(
                "/api/session",
                headers=origin_headers,
                json={"username": "finance", "password": "wrong"},
            )
            assert response.status_code == 401

        limited = client.post(
            "/api/session",
            headers=origin_headers,
            json={"username": "finance", "password": "wrong"},
        )

    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"


def test_session_api_rejects_legacy_post_when_auth0_mode_is_enabled(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory(
        AUTH_MODE="auth0",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        response = client.post("/api/session", headers=origin_headers, json={"username": "finance", "password": "secret-pass"})

    assert response.status_code == 405
    assert response.json()["code"] == "auth_mode_forbidden"
