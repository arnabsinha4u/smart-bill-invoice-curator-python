from __future__ import annotations

from datetime import UTC, datetime

from app.dates import format_date_only


def format_currency(value: float) -> str:
    return f"EUR {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def format_short_date(value: str) -> str:
    return format_date_only(value)


def format_compact_number(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value / 1000:.1f}K".rstrip("0").rstrip(".")
    return str(int(value))


def format_quantity(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def today_utc() -> datetime:
    return datetime.now(UTC)

