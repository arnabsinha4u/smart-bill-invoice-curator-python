from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

AuthMode = Literal["auth0", "legacy"]
SessionProvider = AuthMode
InvoiceStatus = Literal["Verified", "Pending Review", "Draft", "Flagged"]
InvoiceCategory = Literal[
    "Software",
    "Utilities",
    "Rent",
    "Travel",
    "Office Supplies",
    "Professional Services",
    "Shipping",
    "Uncategorized",
]
ExtractionSource = Literal["groq-vision", "groq-text", "demo"]
InvoiceSourceType = Literal["scan", "upload"]
DataSource = Literal["database", "mock"]


class InvoiceLineItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    description: str
    quantity: float
    unitNetAmount: float
    netAmount: float
    taxRate: float
    grossAmount: float


class InvoiceRecord(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    vendorName: str
    invoiceNumber: str
    invoiceDate: str
    dueDate: str | None = None
    category: InvoiceCategory
    status: InvoiceStatus
    currency: Literal["EUR"]
    netAmount: float
    taxAmount: float
    grossAmount: float
    confidence: float
    sourceType: InvoiceSourceType
    archived: bool
    flagged: bool
    notes: str | None = None
    previewDataUrl: str | None = None
    lineItems: list[InvoiceLineItem]
    createdAt: str
    updatedAt: str


class DraftExtraction(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    fileName: str
    mimeType: str
    previewDataUrl: str | None = None
    source: ExtractionSource
    confidence: float
    vendorName: str
    invoiceNumber: str
    invoiceDate: str
    dueDate: str | None = None
    category: InvoiceCategory
    currency: Literal["EUR"]
    notes: str | None = None
    issues: list[str]
    lineItems: list[InvoiceLineItem]
    totalNet: float
    totalTax: float
    totalGross: float
    matched: bool


class InvoiceApiPayload(BaseModel):
    invoice: InvoiceRecord


class InvoiceApiResponse(BaseModel):
    source: DataSource
    invoices: list[InvoiceRecord]


class InvoiceSaveResponse(BaseModel):
    source: DataSource
    invoice: InvoiceRecord


class ExtractionApiResponse(BaseModel):
    draft: DraftExtraction


class SessionProtection(BaseModel):
    database: bool
    extraction: bool


class SessionStatus(BaseModel):
    configured: bool
    authenticated: bool
    protection: SessionProtection
    provider: SessionProvider
    subject: str | None = None
    displayName: str | None = None
    email: str | None = None
    username: str | None = None


class ExtractRequest(BaseModel):
    fileName: str
    mimeType: str
    dataUrl: str
