from __future__ import annotations

import pytest

import app.security as security
from app.config import Settings
from app.security import (
    create_password_hash,
    create_session_token,
    create_workspace_cookie_value,
    verify_password,
    verify_session_token,
    verify_workspace_cookie_value,
)


def test_password_hash_round_trip() -> None:
    password_hash = create_password_hash("correct horse battery staple")

    assert verify_password("correct horse battery staple", password_hash)
    assert not verify_password("wrong-password", password_hash)


def test_session_token_expires_when_clock_passes_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(site_url="http://testserver", env="test", app_session_secret="x" * 32)
    monkeypatch.setattr(security, "time_now_ms", lambda: 1_000)
    token = create_session_token("finance-ops", settings)

    assert token is not None
    assert verify_session_token(token, settings) is not None

    monkeypatch.setattr(security, "time_now_ms", lambda: 1_000 + ((settings.session_duration_seconds + 1) * 1000))
    assert verify_session_token(token, settings) is None


def test_workspace_cookie_round_trip() -> None:
    settings = Settings(site_url="http://testserver", env="test", workspace_state_secret="workspace-secret")
    cookie = create_workspace_cookie_value("workspace-123", settings)

    assert verify_workspace_cookie_value(cookie, settings) == "workspace-123"
