from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import session_scope
from app.line_items import normalize_invoice_record
from app.models import InvoiceLineItemModel, InvoiceRecordModel
from app.schemas import InvoiceLineItem, InvoiceRecord


class InvoiceRepository(Protocol):
    def list_invoices(self) -> list[InvoiceRecord]:
        ...

    def save_invoice(self, invoice: InvoiceRecord) -> InvoiceRecord:
        ...


def ensure_uuid(value: str | None) -> str:
    try:
        return str(uuid.UUID(value or ""))
    except (ValueError, TypeError, AttributeError):
        return str(uuid.uuid4())


def ensure_persistable_invoice_record(invoice: InvoiceRecord) -> InvoiceRecord:
    return invoice.model_copy(
        update={
            "id": ensure_uuid(invoice.id),
            "lineItems": [item.model_copy(update={"id": ensure_uuid(item.id)}) for item in invoice.lineItems],
        }
    )


def map_line_item_model(model: InvoiceLineItemModel) -> InvoiceLineItem:
    return InvoiceLineItem(
        id=model.id,
        description=model.description,
        quantity=float(model.quantity),
        unitNetAmount=float(model.unit_net_amount),
        netAmount=float(model.net_amount),
        taxRate=float(model.tax_rate),
        grossAmount=float(model.gross_amount),
    )


def map_invoice_model(model: InvoiceRecordModel) -> InvoiceRecord:
    return normalize_invoice_record(
        InvoiceRecord(
            id=model.id,
            vendorName=model.vendor_name,
            invoiceNumber=model.invoice_number,
            invoiceDate=model.invoice_date.isoformat(),
            dueDate=model.due_date.isoformat() if model.due_date is not None else None,
            category=model.category,
            status=model.status,
            currency="EUR",
            netAmount=float(model.net_amount),
            taxAmount=float(model.tax_amount),
            grossAmount=float(model.gross_amount),
            confidence=float(model.confidence),
            sourceType=model.source_type,
            archived=model.archived,
            flagged=model.flagged,
            notes=model.notes,
            previewDataUrl=model.preview_data_url,
            lineItems=[map_line_item_model(item) for item in model.line_items],
            createdAt=model.created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            updatedAt=model.updated_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        )
    )


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


class DatabaseInvoiceRepository:
    def list_invoices(self) -> list[InvoiceRecord]:
        with session_scope() as session:
            result = session.execute(
                select(InvoiceRecordModel)
                .options(selectinload(InvoiceRecordModel.line_items))
                .order_by(InvoiceRecordModel.invoice_date.desc())
            )
            return [map_invoice_model(item) for item in result.scalars().all()]

    def save_invoice(self, invoice: InvoiceRecord) -> InvoiceRecord:
        persistable = ensure_persistable_invoice_record(invoice)
        with session_scope() as session:
            existing = session.get(InvoiceRecordModel, persistable.id)
            if existing is None:
                existing = InvoiceRecordModel(id=persistable.id)
                session.add(existing)
            existing.vendor_name = persistable.vendorName
            existing.invoice_number = persistable.invoiceNumber
            existing.invoice_date = parse_date(persistable.invoiceDate)
            existing.due_date = parse_date(persistable.dueDate) if persistable.dueDate else None
            existing.category = persistable.category
            existing.status = persistable.status
            existing.currency = persistable.currency
            existing.net_amount = persistable.netAmount
            existing.tax_amount = persistable.taxAmount
            existing.gross_amount = persistable.grossAmount
            existing.confidence = persistable.confidence
            existing.source_type = persistable.sourceType
            existing.archived = persistable.archived
            existing.flagged = persistable.flagged
            existing.notes = persistable.notes
            existing.preview_data_url = None
            existing.created_at = parse_datetime(persistable.createdAt)
            existing.updated_at = parse_datetime(persistable.updatedAt)
            existing.line_items.clear()
            for position, item in enumerate(persistable.lineItems):
                existing.line_items.append(
                    InvoiceLineItemModel(
                        id=item.id,
                        position=position,
                        description=item.description,
                        quantity=item.quantity,
                        unit_net_amount=item.unitNetAmount,
                        net_amount=item.netAmount,
                        tax_rate=item.taxRate,
                        gross_amount=item.grossAmount,
                    )
                )
            session.flush()
            session.refresh(existing)
            return map_invoice_model(existing)


@dataclass
class DemoInvoiceRepository:
    loader: Callable[[], list[InvoiceRecord]]
    saver: Callable[[list[InvoiceRecord]], None]

    def list_invoices(self) -> list[InvoiceRecord]:
        return self.loader()

    def save_invoice(self, invoice: InvoiceRecord) -> InvoiceRecord:
        persistable = ensure_persistable_invoice_record(invoice)
        current = self.loader()
        without_old = [item for item in current if item.id != persistable.id]
        next_items = [persistable, *without_old]
        self.saver(next_items)
        return persistable
