from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, Text, Uuid, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

DATABASE_SCHEMA = "smart_bill_invoice_curator"


class Base(DeclarativeBase):
    pass


class InvoiceRecordModel(Base):
    __tablename__ = "invoice_records"
    __table_args__ = (
        Index("invoice_records_invoice_date_idx", "invoice_date"),
        Index("invoice_records_archived_idx", "archived"),
        {"schema": DATABASE_SCHEMA},
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()"))
    vendor_name: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_number: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'Draft'"))
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'EUR'"))
    net_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    gross_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, server_default=text("0"))
    source_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'upload'"))
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    preview_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    line_items: Mapped[list[InvoiceLineItemModel]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLineItemModel.position"
    )


class InvoiceLineItemModel(Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (
        Index("invoice_line_items_invoice_id_idx", "invoice_id"),
        {"schema": DATABASE_SCHEMA},
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()"))
    invoice_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False), ForeignKey(f"{DATABASE_SCHEMA}.invoice_records.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False, server_default=text("1"))
    unit_net_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, server_default=text("0"))
    net_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False, server_default=text("0"))
    gross_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)

    invoice: Mapped[InvoiceRecordModel] = relationship(back_populates="line_items")


def sqlalchemy_metadata() -> Any:
    return Base.metadata
