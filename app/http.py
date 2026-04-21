from __future__ import annotations

import json
import time
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse


@dataclass
class RateLimitEntry:
    count: int
    reset_at: float


class HttpError(Exception):
    def __init__(self, status_code: int, message: str, code: str = "bad_request") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code


RATE_LIMIT_STORE: dict[str, RateLimitEntry] = {}


def get_request_origin(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"


def assert_same_origin(request: Request) -> None:
    expected_origin = get_request_origin(request)
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")

    if origin and origin != expected_origin:
        raise HttpError(403, "Cross-origin requests are not allowed.", "origin_forbidden")

    if not origin and referer:
        parsed = urlparse(referer)
        referer_origin = f"{parsed.scheme}://{parsed.netloc}"
        if referer_origin != expected_origin:
            raise HttpError(403, "Cross-origin requests are not allowed.", "origin_forbidden")


async def read_json_body(request: Request, max_bytes: int) -> Any:
    content_length = int(request.headers.get("content-length", "0") or "0")
    if content_length > max_bytes:
        raise HttpError(413, "Request body is too large.", "payload_too_large")
    body = await request.body()
    if len(body) > max_bytes:
        raise HttpError(413, "Request body is too large.", "payload_too_large")
    try:
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise HttpError(400, "Request body must be valid JSON.", "invalid_json") from exc


def get_client_address(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for")
    real_ip = request.headers.get("x-real-ip")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return real_ip or "unknown"


def enforce_rate_limit(*, key: str, limit: int, window_ms: int) -> None:
    now = time.time() * 1000
    current = RATE_LIMIT_STORE.get(key)
    if current is None or current.reset_at <= now:
        RATE_LIMIT_STORE[key] = RateLimitEntry(count=1, reset_at=now + window_ms)
        return
    if current.count >= limit:
        raise HttpError(429, "Too many requests. Try again later.", "rate_limited")
    RATE_LIMIT_STORE[key] = RateLimitEntry(count=current.count + 1, reset_at=current.reset_at)


def json_no_store(body: dict[str, Any], status_code: int = 200) -> JSONResponse:
    response = JSONResponse(content=body, status_code=status_code)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response


def no_store_headers(headers: dict[str, str] | None = None) -> dict[str, str]:
    merged = dict(headers or {})
    merged["Cache-Control"] = "no-store, max-age=0"
    merged["Pragma"] = "no-cache"
    return merged


def handle_route_error(error: Exception) -> JSONResponse:
    if isinstance(error, HttpError):
        return json_no_store({"code": error.code, "message": error.message}, status_code=error.status_code)
    return json_no_store({"code": "internal_error", "message": "The request could not be completed."}, status_code=500)


async def read_upload_bytes(file_reader: Awaitable[bytes], max_bytes: int) -> bytes:
    content = await file_reader
    if len(content) > max_bytes:
        raise HttpError(413, "Request body is too large.", "payload_too_large")
    return content

