from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field

AuthMode = Literal["legacy", "auth0"]


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    env: str = Field(default_factory=lambda: os.getenv("ENV", os.getenv("NODE_ENV", "development")))
    site_url: str = Field(default_factory=lambda: os.getenv("SITE_URL", "http://localhost:8000"))
    auth_mode: AuthMode = Field(default_factory=lambda: cast(AuthMode, os.getenv("AUTH_MODE", "legacy")))
    database_url: str | None = Field(
        default_factory=lambda: os.getenv("DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or os.getenv("SUPABASE_DB_URL")
    )
    groq_api_key: str | None = Field(default_factory=lambda: os.getenv("GROQ_API_KEY"))
    groq_vision_model: str = Field(
        default_factory=lambda: os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")
    )
    groq_text_model: str = Field(default_factory=lambda: os.getenv("GROQ_TEXT_MODEL", "openai/gpt-oss-20b"))
    auth0_domain: str | None = Field(default_factory=lambda: os.getenv("AUTH0_DOMAIN"))
    auth0_client_id: str | None = Field(default_factory=lambda: os.getenv("AUTH0_CLIENT_ID"))
    auth0_client_secret: str | None = Field(default_factory=lambda: os.getenv("AUTH0_CLIENT_SECRET"))
    auth0_scope: str = Field(default_factory=lambda: os.getenv("AUTH0_SCOPE", "openid profile email"))
    app_username: str | None = Field(default_factory=lambda: os.getenv("APP_USERNAME"))
    app_password_hash: str | None = Field(default_factory=lambda: os.getenv("APP_PASSWORD_HASH"))
    app_session_secret: str | None = Field(default_factory=lambda: os.getenv("APP_SESSION_SECRET"))
    session_secret: str = Field(
        default_factory=lambda: os.getenv("SESSION_SECRET")
        or os.getenv("AUTH0_SECRET")
        or os.getenv("WORKSPACE_STATE_SECRET")
        or "smart-bill-invoice-curator-dev-session-secret"
    )
    workspace_state_secret: str = Field(
        default_factory=lambda: os.getenv(
            "WORKSPACE_STATE_SECRET",
            os.getenv("SESSION_SECRET", "smart-bill-invoice-curator-dev-workspace-secret"),
        )
    )
    session_cookie_name: str = "sbic_session"
    session_state_cookie_name: str = "sbic_auth_state"
    workspace_cookie_name: str = "sbic_workspace"
    app_name: str = "Smart Bill Invoice Curator"
    app_description: str = (
        "Secure invoice intake, human-reviewed extraction, and archive-ready billing workflows "
        "for finance teams that need calm operations and clean records."
    )
    session_duration_seconds: int = 60 * 60 * 12
    min_session_secret_length: int = 32
    auth0_login_path: str = "/auth/login"
    auth0_callback_path: str = "/auth/callback"
    auth0_logout_path: str = "/auth/logout"
    auth0_post_logout_path: str = "/login"
    extract_body_limit_bytes: int = 12_000_000
    invoice_body_limit_bytes: int = 300_000
    login_body_limit_bytes: int = 10_000
    uploaded_file_limit_bytes: int = 12_000_000
    temp_preview_limit_bytes: int = 12_000_000
    temp_preview_path_prefix: str = "/workspace/previews"

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def auth0_domain_url(self) -> str | None:
        if not self.auth0_domain:
            return None
        if self.auth0_domain.startswith(("http://", "https://")):
            return self.auth0_domain.rstrip("/")
        return f"https://{self.auth0_domain.rstrip('/')}"

    @property
    def auth0_callback_url(self) -> str:
        return f"{self.site_url.rstrip('/')}{self.auth0_callback_path}"

    @property
    def auth0_post_logout_url(self) -> str:
        return f"{self.site_url.rstrip('/')}{self.auth0_post_logout_path}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
