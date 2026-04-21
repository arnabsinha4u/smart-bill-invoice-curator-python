from __future__ import annotations

from app.dates import normalize_date_only, normalize_iso_datetime


def test_normalize_date_only_accepts_date_and_datetime_inputs() -> None:
    assert normalize_date_only("2026-04-20") == "2026-04-20"
    assert normalize_date_only("2026-04-20T10:15:00+02:00") == "2026-04-20"


def test_normalize_iso_datetime_normalizes_to_utc() -> None:
    assert normalize_iso_datetime("2026-04-20T12:15:00+02:00") == "2026-04-20T10:15:00Z"
    assert normalize_iso_datetime("not-a-date") is None
