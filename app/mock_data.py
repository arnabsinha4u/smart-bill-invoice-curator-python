from __future__ import annotations

import copy
import uuid
from datetime import datetime

from app.line_items import build_line_item, calculate_invoice_totals
from app.schemas import DraftExtraction, InvoiceCategory, InvoiceRecord

NOW = "2026-04-19T10:00:00Z"

MOCK_INVOICES: list[InvoiceRecord] = [
    InvoiceRecord(
        id="inv-aws-q1",
        vendorName="Amazon Web Services",
        invoiceNumber="AWS-2026-0411",
        invoiceDate="2026-04-11",
        dueDate="2026-04-25",
        category="Software",
        status="Verified",
        currency="EUR",
        netAmount=1124.37,
        taxAmount=235.12,
        grossAmount=1359.49,
        confidence=98,
        sourceType="upload",
        archived=False,
        flagged=False,
        notes="Reserved instances renewed for the Amsterdam region.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-aws-1",
                    "description": "Compute and storage",
                    "quantity": 3,
                    "unitNetAmount": 274.79,
                    "netAmount": 824.37,
                    "taxRate": 21,
                    "grossAmount": 997.49,
                }
            ),
            build_line_item(
                {
                    "id": "item-aws-2",
                    "description": "Premium support",
                    "quantity": 1,
                    "unitNetAmount": 300,
                    "netAmount": 300,
                    "taxRate": 21,
                    "grossAmount": 362,
                }
            ),
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-energy-1",
        vendorName="Pacific Energy Co.",
        invoiceNumber="PEC-2026-0382",
        invoiceDate="2026-04-10",
        dueDate="2026-04-22",
        category="Utilities",
        status="Pending Review",
        currency="EUR",
        netAmount=704.54,
        taxAmount=147.95,
        grossAmount=852.49,
        confidence=92,
        sourceType="scan",
        archived=False,
        flagged=True,
        notes="Meter code mismatch detected against the March filing.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-energy-1",
                    "description": "Electricity consumption",
                    "quantity": 1,
                    "unitNetAmount": 617.54,
                    "netAmount": 617.54,
                    "taxRate": 21,
                    "grossAmount": 747.22,
                }
            ),
            build_line_item(
                {
                    "id": "item-energy-2",
                    "description": "Grid delivery fee",
                    "quantity": 1,
                    "unitNetAmount": 87,
                    "netAmount": 87,
                    "taxRate": 21,
                    "grossAmount": 105.27,
                }
            ),
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-rent-1",
        vendorName="Skyline Workspace",
        invoiceNumber="SKY-2026-04",
        invoiceDate="2026-04-01",
        dueDate="2026-04-05",
        category="Rent",
        status="Verified",
        currency="EUR",
        netAmount=2850,
        taxAmount=598.5,
        grossAmount=3448.5,
        confidence=99,
        sourceType="upload",
        archived=True,
        flagged=False,
        notes="Main Amsterdam office rent.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-rent-1",
                    "description": "Office lease",
                    "quantity": 1,
                    "unitNetAmount": 2850,
                    "netAmount": 2850,
                    "taxRate": 21,
                    "grossAmount": 3448.5,
                }
            )
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-travel-1",
        vendorName="KLM Corporate",
        invoiceNumber="KLM-83014",
        invoiceDate="2026-04-06",
        dueDate="2026-04-20",
        category="Travel",
        status="Draft",
        currency="EUR",
        netAmount=412.54,
        taxAmount=24.75,
        grossAmount=437.29,
        confidence=88,
        sourceType="scan",
        archived=False,
        flagged=False,
        notes="Conference travel to Berlin.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-travel-1",
                    "description": "Return flight AMS-BER",
                    "quantity": 1,
                    "unitNetAmount": 412.54,
                    "netAmount": 412.54,
                    "taxRate": 6,
                    "grossAmount": 437.29,
                }
            )
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-office-1",
        vendorName="Nordic Office Supply",
        invoiceNumber="NOS-11003",
        invoiceDate="2026-03-29",
        dueDate="2026-04-12",
        category="Office Supplies",
        status="Verified",
        currency="EUR",
        netAmount=164.9,
        taxAmount=34.63,
        grossAmount=199.53,
        confidence=97,
        sourceType="upload",
        archived=True,
        flagged=False,
        notes="Quarterly stationery replenishment.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-office-1",
                    "description": "Stationery pack",
                    "quantity": 10,
                    "unitNetAmount": 16.49,
                    "netAmount": 164.9,
                    "taxRate": 21,
                    "grossAmount": 199.53,
                }
            )
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-shipping-1",
        vendorName="Global Logistics Ltd.",
        invoiceNumber="GLL-7204",
        invoiceDate="2026-04-08",
        dueDate="2026-04-18",
        category="Shipping",
        status="Verified",
        currency="EUR",
        netAmount=129.5,
        taxAmount=27.2,
        grossAmount=156.7,
        confidence=96,
        sourceType="upload",
        archived=True,
        flagged=False,
        notes="European sample shipments.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-shipping-1",
                    "description": "Regional courier service",
                    "quantity": 2,
                    "unitNetAmount": 64.75,
                    "netAmount": 129.5,
                    "taxRate": 21,
                    "grossAmount": 156.7,
                }
            )
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
    InvoiceRecord(
        id="inv-consulting-1",
        vendorName="Studio Mercer",
        invoiceNumber="SM-2614",
        invoiceDate="2026-04-14",
        dueDate="2026-04-29",
        category="Professional Services",
        status="Pending Review",
        currency="EUR",
        netAmount=1860,
        taxAmount=390.6,
        grossAmount=2250.6,
        confidence=93,
        sourceType="scan",
        archived=False,
        flagged=False,
        notes="Brand sprint facilitation and synthesis.",
        lineItems=[
            build_line_item(
                {
                    "id": "item-consulting-1",
                    "description": "Strategy workshop day",
                    "quantity": 2,
                    "unitNetAmount": 600,
                    "netAmount": 1200,
                    "taxRate": 21,
                    "grossAmount": 1452,
                }
            ),
            build_line_item(
                {
                    "id": "item-consulting-2",
                    "description": "Insight deck and summary pack",
                    "quantity": 3,
                    "unitNetAmount": 220,
                    "netAmount": 660,
                    "taxRate": 21,
                    "grossAmount": 798.6,
                }
            ),
        ],
        createdAt=NOW,
        updatedAt=NOW,
    ),
]

SAMPLE_DRAFT_EXTRACTION = DraftExtraction(
    id="draft-sample-1",
    fileName="INV-2026-0812.pdf",
    mimeType="application/pdf",
    source="demo",
    confidence=96,
    vendorName="Studio Mercer",
    invoiceNumber="SM-2614",
    invoiceDate="2026-04-14",
    dueDate="2026-04-29",
    category="Professional Services",
    currency="EUR",
    notes="Auto-matched against an existing supplier profile.",
    issues=["VAT rate confirmed at 21%.", "Vendor name matched with 93% confidence."],
    lineItems=[
        build_line_item(
            {
                "id": "draft-item-1",
                "description": "Strategy workshop day",
                "quantity": 2,
                "unitNetAmount": 600,
                "netAmount": 1200,
                "taxRate": 21,
                "grossAmount": 1452,
            }
        ),
        build_line_item(
            {
                "id": "draft-item-2",
                "description": "Insight deck and summary pack",
                "quantity": 3,
                "unitNetAmount": 220,
                "netAmount": 660,
                "taxRate": 21,
                "grossAmount": 798.6,
            }
        ),
    ],
    totalNet=1860,
    totalTax=390.6,
    totalGross=2250.6,
    matched=True,
)

FALLBACK_CATEGORIES: list[InvoiceCategory] = [
    "Software",
    "Utilities",
    "Rent",
    "Travel",
    "Office Supplies",
    "Professional Services",
    "Shipping",
]


def clone_mock_invoices() -> list[InvoiceRecord]:
    return [InvoiceRecord.model_validate(item.model_dump()) for item in copy.deepcopy(MOCK_INVOICES)]


def build_demo_extraction(file_name: str | None = None, mime_type: str | None = None) -> DraftExtraction:
    normalized_name = (file_name or "invoice-upload").rsplit(".", 1)[0]
    seed = len(normalized_name) % len(FALLBACK_CATEGORIES)
    category = FALLBACK_CATEGORIES[seed]
    base = 120 + seed * 15
    tax_rate = 21 if seed % 2 == 0 else 9
    primary_quantity = 2 if seed % 3 == 0 else 1
    line_items = [
        build_line_item(
            {
                "id": str(uuid.uuid4()),
                "description": "Primary service line",
                "quantity": primary_quantity,
                "unitNetAmount": round(base / primary_quantity, 2),
                "taxRate": tax_rate,
            }
        ),
        build_line_item(
            {
                "id": str(uuid.uuid4()),
                "description": "Processing or handling fee",
                "quantity": 1,
                "unitNetAmount": round(base * 0.18, 2),
                "taxRate": tax_rate,
            }
        ),
    ]
    totals = calculate_invoice_totals(line_items)
    year = datetime.now().year
    vendor_name = normalized_name.replace("-", " ").replace("_", " ").title()
    return SAMPLE_DRAFT_EXTRACTION.model_copy(
        update={
            "id": str(uuid.uuid4()),
            "fileName": file_name or SAMPLE_DRAFT_EXTRACTION.fileName,
            "mimeType": mime_type or SAMPLE_DRAFT_EXTRACTION.mimeType,
            "vendorName": vendor_name,
            "invoiceNumber": f"AUTO-{year}-{seed + 101:03d}",
            "category": category,
            "lineItems": line_items,
            "totalNet": totals["totalNet"],
            "totalTax": totals["totalTax"],
            "totalGross": totals["totalGross"],
            "confidence": 84 + seed,
            "matched": seed % 2 == 0,
            "notes": "Demo extraction used because no Groq key is configured yet.",
            "issues": [
                "Review supplier name before archiving.",
                "Confirm VAT rate if the original document was a scanned PDF.",
            ],
        }
    )

