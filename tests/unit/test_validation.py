from __future__ import annotations

import uuid

import pytest

from app.http import HttpError
from app.repositories import ensure_persistable_invoice_record
from app.schemas import InvoiceApiPayload, InvoiceLineItem, InvoiceRecord
from app.validation import validate_extract_payload, validate_invoice_payload


def sample_invoice_record() -> InvoiceRecord:
    return InvoiceRecord(
        id="not-a-uuid",
        vendorName="Example Supplier",
        invoiceNumber="EX-1001",
        invoiceDate="2026-04-20",
        dueDate="2026-04-27",
        category="Software",
        status="Draft",
        currency="EUR",
        netAmount=100,
        taxAmount=21,
        grossAmount=121,
        confidence=92,
        sourceType="upload",
        archived=False,
        flagged=False,
        notes="Seeded during tests.",
        previewDataUrl=None,
        lineItems=[
            InvoiceLineItem(
                id="not-a-line-uuid",
                description="Platform license",
                quantity=1,
                unitNetAmount=100,
                netAmount=100,
                taxRate=21,
                grossAmount=121,
            )
        ],
        createdAt="2026-04-20T09:00:00Z",
        updatedAt="2026-04-20T09:00:00Z",
    )


def test_validate_extract_payload_rejects_mime_mismatch() -> None:
    with pytest.raises(HttpError):
        validate_extract_payload(
            {
                "fileName": "invoice.pdf",
                "mimeType": "application/pdf",
                "dataUrl": "data:image/png;base64,abcd",
            }
        )


def test_validate_invoice_payload_normalizes_invoice_id() -> None:
    payload = InvoiceApiPayload(invoice=sample_invoice_record())
    validated = validate_invoice_payload(payload)

    uuid.UUID(validated.id)


def test_ensure_persistable_invoice_record_normalizes_line_item_ids() -> None:
    persistable = ensure_persistable_invoice_record(sample_invoice_record())

    uuid.UUID(persistable.id)
    uuid.UUID(persistable.lineItems[0].id)
