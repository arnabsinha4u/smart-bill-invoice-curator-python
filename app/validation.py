from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.http import HttpError
from app.schemas import (
    DraftExtraction,
    ExtractRequest,
    InvoiceApiPayload,
    InvoiceCategory,
    InvoiceRecord,
    InvoiceSourceType,
    InvoiceStatus,
)

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "application/pdf"}
ALLOWED_CATEGORIES: set[InvoiceCategory] = {
    "Software",
    "Utilities",
    "Rent",
    "Travel",
    "Office Supplies",
    "Professional Services",
    "Shipping",
    "Uncategorized",
}
ALLOWED_STATUSES: set[InvoiceStatus] = {"Verified", "Pending Review", "Draft", "Flagged"}
ALLOWED_SOURCE_TYPES: set[InvoiceSourceType] = {"scan", "upload"}


def assert_string(value: Any, field: str, max_length: int, min_length: int = 1) -> str:
    if not isinstance(value, str):
        raise HttpError(400, f"{field} must be a string.", "invalid_payload")
    normalized = value.strip()
    if len(normalized) < min_length or len(normalized) > max_length:
        raise HttpError(400, f"{field} has an invalid length.", "invalid_payload")
    return normalized


def assert_optional_string(value: Any, field: str, max_length: int) -> str | None:
    if value in (None, "", []):
        return None
    return assert_string(value, field, max_length)


def assert_number(value: Any, field: str, min_value: float, max_value: float) -> float:
    if not isinstance(value, (int, float)) or not min_value <= float(value) <= max_value:
        raise HttpError(400, f"{field} must be between {min_value} and {max_value}.", "invalid_payload")
    return float(value)


def assert_date(value: Any, field: str, required: bool = True) -> str | None:
    if value in (None, ""):
        if required:
            raise HttpError(400, f"{field} is required.", "invalid_payload")
        return None
    normalized = assert_string(value, field, 10, 10)
    try:
        datetime.strptime(normalized, "%Y-%m-%d")
    except ValueError as exc:
        raise HttpError(400, f"{field} must use YYYY-MM-DD.", "invalid_payload") from exc
    return normalized


def assert_iso_datetime(value: Any, field: str) -> str:
    normalized = assert_string(value, field, 64, 10)
    try:
        return datetime.fromisoformat(normalized.replace("Z", "+00:00")).astimezone(UTC).isoformat().replace("+00:00", "Z")
    except ValueError as exc:
        raise HttpError(400, f"{field} must be an ISO timestamp.", "invalid_payload") from exc


def validate_extract_payload(body: dict[str, Any]) -> ExtractRequest:
    file_name = assert_string(body.get("fileName"), "fileName", 140)
    mime_type = assert_string(body.get("mimeType"), "mimeType", 80)
    data_url = assert_string(body.get("dataUrl"), "dataUrl", 12_000_000)
    if mime_type not in ALLOWED_MIME_TYPES:
        raise HttpError(400, "mimeType is not supported.", "invalid_payload")
    if not data_url.startswith(f"data:{mime_type};base64,"):
        raise HttpError(400, "dataUrl must match the declared mimeType.", "invalid_payload")
    return ExtractRequest(fileName=file_name, mimeType=mime_type, dataUrl=data_url)


def validate_invoice_payload(body: InvoiceApiPayload) -> InvoiceRecord:
    invoice = body.invoice
    if invoice.category not in ALLOWED_CATEGORIES:
        raise HttpError(400, "invoice.category is invalid.", "invalid_payload")
    if invoice.status not in ALLOWED_STATUSES:
        raise HttpError(400, "invoice.status is invalid.", "invalid_payload")
    if invoice.sourceType not in ALLOWED_SOURCE_TYPES:
        raise HttpError(400, "invoice.sourceType is invalid.", "invalid_payload")
    if invoice.currency != "EUR":
        raise HttpError(400, "invoice.currency must be EUR.", "invalid_payload")
    if not invoice.lineItems or len(invoice.lineItems) > 200:
        raise HttpError(400, "invoice.lineItems must contain between 1 and 200 items.", "invalid_payload")

    return InvoiceRecord(
        id=str(uuid.UUID(invoice.id)) if _is_uuid(invoice.id) else str(uuid.uuid4()),
        vendorName=assert_string(invoice.vendorName, "invoice.vendorName", 160),
        invoiceNumber=assert_string(invoice.invoiceNumber, "invoice.invoiceNumber", 120),
        invoiceDate=assert_date(invoice.invoiceDate, "invoice.invoiceDate") or "",
        dueDate=assert_date(invoice.dueDate, "invoice.dueDate", required=False),
        category=invoice.category,
        status=invoice.status,
        currency="EUR",
        netAmount=assert_number(invoice.netAmount, "invoice.netAmount", 0, 100000000),
        taxAmount=assert_number(invoice.taxAmount, "invoice.taxAmount", 0, 100000000),
        grossAmount=assert_number(invoice.grossAmount, "invoice.grossAmount", 0, 100000000),
        confidence=assert_number(invoice.confidence, "invoice.confidence", 0, 100),
        sourceType=invoice.sourceType,
        archived=bool(invoice.archived),
        flagged=bool(invoice.flagged),
        notes=assert_optional_string(invoice.notes, "invoice.notes", 2000),
        previewDataUrl=assert_optional_string(invoice.previewDataUrl, "invoice.previewDataUrl", 1200),
        lineItems=invoice.lineItems,
        createdAt=assert_iso_datetime(invoice.createdAt, "invoice.createdAt"),
        updatedAt=assert_iso_datetime(invoice.updatedAt, "invoice.updatedAt"),
    )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def draft_from_form(form: dict[str, Any], existing: DraftExtraction) -> DraftExtraction:
    descriptions = list(form.get("line_item_description", []))
    quantities = list(form.get("line_item_quantity", []))
    unit_net_amounts = list(form.get("line_item_unit_net", []))
    tax_rates = list(form.get("line_item_tax", []))
    line_item_ids = list(form.get("line_item_id", []))

    from app.line_items import build_line_item, calculate_invoice_totals

    line_items = []
    for index, description in enumerate(descriptions):
        line_items.append(
            build_line_item(
                {
                    "id": line_item_ids[index] if index < len(line_item_ids) else None,
                    "description": description,
                    "quantity": quantities[index] if index < len(quantities) else 1,
                    "unitNetAmount": unit_net_amounts[index] if index < len(unit_net_amounts) else 0,
                    "taxRate": tax_rates[index] if index < len(tax_rates) else 21,
                    "grossAmount": None,
                }
            )
        )

    totals = calculate_invoice_totals(line_items)
    return existing.model_copy(
        update={
            "vendorName": assert_string(form.get("vendor_name"), "vendor_name", 160),
            "invoiceNumber": assert_string(form.get("invoice_number"), "invoice_number", 120),
            "invoiceDate": assert_date(form.get("invoice_date"), "invoice_date") or existing.invoiceDate,
            "dueDate": assert_date(form.get("due_date"), "due_date", required=False),
            "category": form.get("category") if form.get("category") in ALLOWED_CATEGORIES else existing.category,
            "notes": assert_optional_string(form.get("notes"), "notes", 2000),
            "lineItems": line_items,
            "totalNet": totals["totalNet"],
            "totalTax": totals["totalTax"],
            "totalGross": totals["totalGross"],
        }
    )

