from __future__ import annotations

from datetime import UTC, datetime

DATE_ONLY_FORMAT = "%Y-%m-%d"


def normalize_date_only(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    try:
        if len(normalized) == 10:
            return datetime.strptime(normalized, DATE_ONLY_FORMAT).strftime(DATE_ONLY_FORMAT)
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        return parsed.astimezone(UTC).strftime(DATE_ONLY_FORMAT)
    except ValueError:
        return None


def normalize_iso_datetime(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except ValueError:
        return None


def format_date_only(value: object, fallback: str = "Unknown date") -> str:
    normalized = normalize_date_only(value)
    if normalized is None:
        return fallback
    parsed = datetime.strptime(normalized, DATE_ONLY_FORMAT)
    return parsed.strftime("%d %b %Y")

