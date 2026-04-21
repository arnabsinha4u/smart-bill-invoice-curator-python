from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from itsdangerous import BadSignature, URLSafeSerializer

from app.config import Settings, get_settings
from app.schemas import SessionProtection


@dataclass(frozen=True)
class SessionPayload:
    usr: str
    exp: int


def _base64url_encode(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("utf-8").rstrip("=")


def _base64url_decode(value: str) -> str:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(f"{value}{padding}".encode()).decode("utf-8")


def _sign_value(value: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")


def create_password_hash(password: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=64)
    return f"scrypt${salt}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected_hash = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    actual_hash = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=64)
    try:
        expected_bytes = bytes.fromhex(expected_hash)
    except ValueError:
        return False
    return hmac.compare_digest(actual_hash, expected_bytes)


def is_app_auth_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(
        cfg.app_username
        and cfg.app_password_hash
        and cfg.app_session_secret
        and len(cfg.app_session_secret) >= cfg.min_session_secret_length
    )


def get_workspace_protection(settings: Settings | None = None) -> SessionProtection:
    cfg = settings or get_settings()
    return SessionProtection(database=bool(cfg.database_url), extraction=bool(cfg.groq_api_key))


def create_session_token(username: str, settings: Settings | None = None) -> str | None:
    cfg = settings or get_settings()
    secret = cfg.app_session_secret or ""
    if not secret:
        return None
    payload = json.dumps({"usr": username, "exp": int(time_now_ms() + cfg.session_duration_seconds * 1000)}, separators=(",", ":"))
    encoded_payload = _base64url_encode(payload)
    signature = _sign_value(encoded_payload, secret)
    return f"{encoded_payload}.{signature}"


def verify_session_token(token: str | None, settings: Settings | None = None) -> SessionPayload | None:
    cfg = settings or get_settings()
    secret = cfg.app_session_secret or ""
    if not token or not secret:
        return None
    try:
        encoded_payload, provided_signature = token.split(".", 1)
    except ValueError:
        return None
    expected_signature = _sign_value(encoded_payload, secret)
    if not hmac.compare_digest(expected_signature, provided_signature):
        return None
    try:
        payload = json.loads(_base64url_decode(encoded_payload))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    username = payload.get("usr")
    exp = payload.get("exp")
    if not isinstance(username, str) or not isinstance(exp, int) or exp <= time_now_ms():
        return None
    return SessionPayload(usr=username, exp=exp)


def workspace_cookie_serializer(settings: Settings | None = None) -> URLSafeSerializer:
    cfg = settings or get_settings()
    return URLSafeSerializer(cfg.workspace_state_secret, salt="sbic-workspace")


def create_workspace_cookie_value(workspace_id: str, settings: Settings | None = None) -> str:
    return workspace_cookie_serializer(settings).dumps({"wid": workspace_id})


def verify_workspace_cookie_value(value: str | None, settings: Settings | None = None) -> str | None:
    if not value:
        return None
    serializer = workspace_cookie_serializer(settings)
    try:
        payload = serializer.loads(value)
    except BadSignature:
        return None
    workspace_id = payload.get("wid")
    return workspace_id if isinstance(workspace_id, str) else None


def time_now_ms() -> int:
    return int(time.time() * 1000)
