from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import get_settings
from app.db import get_engine, get_session_factory
from app.http import RATE_LIMIT_STORE
from app.workspace import WORKSPACE_STORE

TEST_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9p4L1xkAAAAASUVORK5CYII="
)
TestClientFactory = Callable[..., AbstractContextManager[TestClient]]

ENV_KEYS = [
    "ENV",
    "SITE_URL",
    "AUTH_MODE",
    "AUTH0_DOMAIN",
    "AUTH0_CLIENT_ID",
    "AUTH0_CLIENT_SECRET",
    "AUTH0_SCOPE",
    "SESSION_SECRET",
    "DATABASE_URL",
    "POSTGRES_URL",
    "SUPABASE_DB_URL",
    "GROQ_API_KEY",
    "GROQ_VISION_MODEL",
    "GROQ_TEXT_MODEL",
    "APP_USERNAME",
    "APP_PASSWORD_HASH",
    "APP_SESSION_SECRET",
    "WORKSPACE_STATE_SECRET",
]


def clear_runtime_state() -> None:
    RATE_LIMIT_STORE.clear()
    WORKSPACE_STORE.clear()
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()


def apply_env(monkeypatch: pytest.MonkeyPatch, **env: str | None) -> None:
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    clear_runtime_state()


@pytest.fixture(autouse=True)
def reset_test_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("SITE_URL", "http://testserver")
    monkeypatch.setattr(main, "initialize_database", lambda: None)
    clear_runtime_state()
    yield
    clear_runtime_state()


@pytest.fixture
def origin_headers() -> dict[str, str]:
    return {"origin": "http://testserver"}


@pytest.fixture
def client_factory(monkeypatch: pytest.MonkeyPatch) -> TestClientFactory:
    @contextmanager
    def factory(**env: str | None) -> Iterator[TestClient]:
        apply_env(monkeypatch, **env)
        with TestClient(main.app) as client:
            yield client
        clear_runtime_state()

    return factory
