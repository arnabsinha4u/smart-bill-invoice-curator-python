from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from fastapi.testclient import TestClient

from app.security import create_password_hash

TestClientFactory = Callable[..., AbstractContextManager[TestClient]]


def test_session_status_defaults_to_unconfigured(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.get("/api/session")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert response.json() == {
        "configured": False,
        "authenticated": False,
        "protection": {"database": False, "extraction": False},
        "username": None,
    }


def test_session_login_and_logout_cycle(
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
    assert "sbic_session=" in login.headers["set-cookie"]
    assert status_after_login.json()["authenticated"] is True
    assert logout.status_code == 200
    assert logout.json()["authenticated"] is False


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
