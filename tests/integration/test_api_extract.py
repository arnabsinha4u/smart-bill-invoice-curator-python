from __future__ import annotations

import base64
from collections.abc import Callable
from contextlib import AbstractContextManager

from fastapi.testclient import TestClient

from app.security import create_password_hash

TestClientFactory = Callable[..., AbstractContextManager[TestClient]]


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
        GROQ_API_KEY="dummy-key",
        APP_USERNAME="finance",
        APP_PASSWORD_HASH=create_password_hash("secret-pass"),
        APP_SESSION_SECRET="x" * 32,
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
