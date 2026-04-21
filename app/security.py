from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from authlib.integrations.starlette_client import OAuth
from fastapi import Request
from itsdangerous import BadSignature, URLSafeSerializer

from app.config import Settings, get_settings
from app.schemas import SessionProtection, SessionStatus

AUTH0_SESSION_KEY = "sbic_auth0_identity"


@dataclass(frozen=True)
class SessionPayload:
    usr: str
    exp: int


@dataclass(frozen=True)
class SessionIdentity:
    provider: str
    subject: str | None = None
    display_name: str | None = None
    email: str | None = None
    username: str | None = None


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


def get_auth_mode(settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    return "auth0" if cfg.auth_mode == "auth0" else "legacy"


def is_legacy_auth_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(
        cfg.app_username
        and cfg.app_password_hash
        and cfg.app_session_secret
        and len(cfg.app_session_secret) >= cfg.min_session_secret_length
    )


def is_auth0_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(cfg.auth0_domain_url and cfg.auth0_client_id and cfg.auth0_client_secret and cfg.session_secret)


def is_auth_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return is_auth0_configured(cfg) if get_auth_mode(cfg) == "auth0" else is_legacy_auth_configured(cfg)


def is_app_auth_configured(settings: Settings | None = None) -> bool:
    return is_auth_configured(settings)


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


def normalize_auth0_identity(payload: Mapping[str, object]) -> SessionIdentity:
    raw_subject = payload.get("sub")
    raw_email = payload.get("email")
    subject = raw_subject if isinstance(raw_subject, str) else None
    email = raw_email if isinstance(raw_email, str) else None
    display_name = next(
        (
            value
            for value in (payload.get("name"), payload.get("nickname"), payload.get("given_name"))
            if isinstance(value, str) and value
        ),
        None,
    )
    username: str | None = display_name or email or subject
    return SessionIdentity(
        provider="auth0",
        subject=subject,
        display_name=display_name,
        email=email,
        username=username,
    )


def legacy_session_identity_from_request(request: Request, settings: Settings | None = None) -> SessionIdentity | None:
    cfg = settings or get_settings()
    payload = verify_session_token(request.cookies.get(cfg.session_cookie_name), cfg)
    if payload is None:
        return None
    return SessionIdentity(
        provider="legacy",
        subject=payload.usr,
        display_name=payload.usr,
        username=payload.usr,
    )


def auth0_session_identity_from_request(request: Request, settings: Settings | None = None) -> SessionIdentity | None:
    cfg = settings or get_settings()
    if not is_auth0_configured(cfg):
        return None
    raw_payload = request.session.get(AUTH0_SESSION_KEY)
    if not isinstance(raw_payload, dict):
        return None
    return normalize_auth0_identity(raw_payload)


def session_identity_from_request(request: Request, settings: Settings | None = None) -> SessionIdentity | None:
    cfg = settings or get_settings()
    if not is_auth_configured(cfg):
        return None
    if get_auth_mode(cfg) == "auth0":
        return auth0_session_identity_from_request(request, cfg)
    return legacy_session_identity_from_request(request, cfg)


def session_status_from_request(request: Request, settings: Settings | None = None) -> SessionStatus:
    cfg = settings or get_settings()
    identity = session_identity_from_request(request, cfg)
    return SessionStatus(
        configured=is_auth_configured(cfg),
        authenticated=bool(identity),
        protection=get_workspace_protection(cfg),
        provider=get_auth_mode(cfg),
        subject=identity.subject if identity else None,
        displayName=identity.display_name if identity else None,
        email=identity.email if identity else None,
        username=identity.username if identity else None,
    )


def create_auth0_client(settings: Settings | None = None) -> Any:
    cfg = settings or get_settings()
    if not is_auth0_configured(cfg) or cfg.auth0_domain_url is None:
        raise RuntimeError("Auth0 is not configured.")
    oauth = OAuth()
    oauth.register(
        name="auth0",
        client_id=cfg.auth0_client_id,
        client_secret=cfg.auth0_client_secret,
        server_metadata_url=f"{cfg.auth0_domain_url}/.well-known/openid-configuration",
        client_kwargs={"scope": cfg.auth0_scope},
    )
    client = oauth.create_client("auth0")
    if client is None:
        raise RuntimeError("Auth0 client initialization failed.")
    return client


def store_auth0_identity(request: Request, payload: Mapping[str, object]) -> SessionIdentity:
    identity = normalize_auth0_identity(payload)
    request.session[AUTH0_SESSION_KEY] = dict(payload)
    return identity


def clear_auth0_identity(request: Request) -> None:
    request.session.pop(AUTH0_SESSION_KEY, None)


def build_auth0_logout_url(settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    if cfg.auth0_domain_url is None or cfg.auth0_client_id is None:
        raise RuntimeError("Auth0 is not configured.")
    query = urlencode({"client_id": cfg.auth0_client_id, "returnTo": cfg.auth0_post_logout_url})
    return f"{cfg.auth0_domain_url}/v2/logout?{query}"


def time_now_ms() -> int:
    return int(time.time() * 1000)
