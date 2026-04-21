from __future__ import annotations

import base64
from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest
from fastapi.testclient import TestClient

import app.main as main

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


def build_image_payload() -> dict[str, str]:
    png_data = base64.b64encode(
        base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9p4L1xkAAAAASUVORK5CYII=")
    ).decode("utf-8")
    return {
        "fileName": "invoice.png",
        "mimeType": "image/png",
        "dataUrl": f"data:image/png;base64,{png_data}",
    }


def test_extract_returns_demo_draft_without_groq_key(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory() as client:
        response = client.post("/api/extract", headers=origin_headers, json=build_image_payload())

    body = response.json()
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert body["draft"]["source"] == "demo"
    assert body["draft"]["currency"] == "EUR"
    assert body["draft"]["previewDataUrl"].startswith("/workspace/previews/")


def test_extract_rejects_invalid_origin(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.post("/api/extract", headers={"origin": "https://evil.example"}, json=build_image_payload())

    assert response.status_code == 403
    assert response.json()["code"] == "origin_forbidden"


def test_extract_requires_auth_when_live_extraction_is_enabled(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory(
        AUTH_MODE="auth0",
        GROQ_API_KEY="dummy-key",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        response = client.post("/api/extract", headers=origin_headers, json=build_image_payload())

    assert response.status_code == 401
    assert response.json()["code"] == "auth_required"


def test_extract_rate_limit_applies_per_client(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory() as client:
        for _ in range(8):
            response = client.post("/api/extract", headers=origin_headers, json=build_image_payload())
            assert response.status_code == 200

        limited = client.post("/api/extract", headers=origin_headers, json=build_image_payload())

    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"


def test_extract_rejects_invalid_payload(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    payload = build_image_payload()
    payload["dataUrl"] = "data:image/jpeg;base64,abcd"

    with client_factory() as client:
        response = client.post("/api/extract", headers=origin_headers, json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_payload"


def test_extract_allows_authenticated_auth0_session(
    client_factory: TestClientFactory,
    monkeypatch: pytest.MonkeyPatch,
    origin_headers: dict[str, str],
) -> None:
    monkeypatch.setattr(main, "create_auth0_client", lambda: FakeAuth0Client())

    with client_factory(
        AUTH_MODE="auth0",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        client.get("/auth/callback", follow_redirects=False)
        response = client.post("/api/extract", headers=origin_headers, json=build_image_payload())

    assert response.status_code == 200
    assert response.json()["draft"]["source"] == "demo"
