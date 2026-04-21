from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.repositories import DemoInvoiceRepository
from app.workspace import get_workspace_state, list_demo_invoices, save_demo_invoices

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


def sample_invoice_payload() -> dict[str, object]:
    return {
        "invoice": {
            "id": "draft-custom-id",
            "vendorName": "Example Supplier",
            "invoiceNumber": "EX-1001",
            "invoiceDate": "2026-04-20",
            "dueDate": "2026-04-27",
            "category": "Software",
            "status": "Draft",
            "currency": "EUR",
            "netAmount": 100,
            "taxAmount": 21,
            "grossAmount": 121,
            "confidence": 91,
            "sourceType": "upload",
            "archived": False,
            "flagged": False,
            "notes": "Created from tests.",
            "previewDataUrl": None,
            "lineItems": [
                {
                    "id": "draft-line-id",
                    "description": "Platform license",
                    "quantity": 1,
                    "unitNetAmount": 100,
                    "netAmount": 100,
                    "taxRate": 21,
                    "grossAmount": 121,
                }
            ],
            "createdAt": "2026-04-20T09:00:00Z",
            "updatedAt": "2026-04-20T09:00:00Z",
        }
    }


def test_invoices_get_returns_mock_data_and_no_store(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.get("/api/invoices")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert response.json()["source"] == "mock"
    assert len(response.json()["invoices"]) >= 1


def test_invoices_post_saves_to_mock_workspace_and_normalizes_ids(
    client_factory: TestClientFactory,
    origin_headers: dict[str, str],
) -> None:
    with client_factory() as client:
        save = client.post("/api/invoices", headers=origin_headers, json=sample_invoice_payload())
        listing = client.get("/api/invoices")

    saved_invoice = save.json()["invoice"]
    uuid.UUID(saved_invoice["id"])
    uuid.UUID(saved_invoice["lineItems"][0]["id"])
    assert save.status_code == 200
    assert save.json()["source"] == "mock"
    assert any(invoice["invoiceNumber"] == "EX-1001" for invoice in listing.json()["invoices"])


def test_invoices_reject_cross_origin_write(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.post(
            "/api/invoices",
            headers={"origin": "https://evil.example"},
            json=sample_invoice_payload(),
        )

    assert response.status_code == 403
    assert response.json()["code"] == "origin_forbidden"


def test_invoices_require_auth_when_database_is_enabled(client_factory: TestClientFactory) -> None:
    with client_factory(
        AUTH_MODE="auth0",
        DATABASE_URL="postgresql://example.invalid/db",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        response = client.get("/api/invoices")

    assert response.status_code == 401
    assert response.json()["code"] == "auth_required"


def test_invoices_can_serve_database_source_without_real_database(
    client_factory: TestClientFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_invoice_repository_for_request(request, session_status):
        workspace_id, workspace, workspace_cookie_value = get_workspace_state(request)
        repository = DemoInvoiceRepository(
            loader=lambda: list_demo_invoices(workspace),
            saver=lambda items: save_demo_invoices(workspace, items),
        )
        return workspace_id, workspace, workspace_cookie_value, "database", repository

    monkeypatch.setattr(main, "invoice_repository_for_request", fake_invoice_repository_for_request)
    monkeypatch.setattr(main, "create_auth0_client", lambda: FakeAuth0Client())

    with client_factory(
        AUTH_MODE="auth0",
        DATABASE_URL="postgresql://example.invalid/db",
        AUTH0_DOMAIN="tenant.example.auth0.com",
        AUTH0_CLIENT_ID="client-id",
        AUTH0_CLIENT_SECRET="client-secret",
    ) as client:
        login = client.get("/auth/callback", follow_redirects=False)
        response = client.get("/api/invoices")

    assert login.status_code == 303
    assert response.status_code == 200
    assert response.json()["source"] == "database"
