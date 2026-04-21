from __future__ import annotations

import os
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    env: str = Field(default_factory=lambda: os.getenv("ENV", os.getenv("NODE_ENV", "development")))
    site_url: str = Field(default_factory=lambda: os.getenv("SITE_URL", "http://localhost:8000"))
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
    app_username: str | None = Field(default_factory=lambda: os.getenv("APP_USERNAME"))
    app_password_hash: str | None = Field(default_factory=lambda: os.getenv("APP_PASSWORD_HASH"))
    app_session_secret: str | None = Field(default_factory=lambda: os.getenv("APP_SESSION_SECRET"))
    workspace_state_secret: str = Field(
        default_factory=lambda: os.getenv(
            "WORKSPACE_STATE_SECRET",
            os.getenv("APP_SESSION_SECRET", "smart-bill-invoice-curator-dev-workspace-secret"),
        )
    )
    session_cookie_name: str = "sbic_session"
    workspace_cookie_name: str = "sbic_workspace"
    app_name: str = "Smart Bill Invoice Curator"
    app_description: str = (
        "Secure invoice intake, human-reviewed extraction, and archive-ready billing workflows "
        "for finance teams that need calm operations and clean records."
    )
    session_duration_seconds: int = 60 * 60 * 12
    min_session_secret_length: int = 32
    extract_body_limit_bytes: int = 12_000_000
    invoice_body_limit_bytes: int = 300_000
    login_body_limit_bytes: int = 10_000
    uploaded_file_limit_bytes: int = 12_000_000
    temp_preview_limit_bytes: int = 12_000_000
    temp_preview_path_prefix: str = "/workspace/previews"

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

