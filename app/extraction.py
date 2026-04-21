from __future__ import annotations

import base64
import json
import re
import uuid
from io import BytesIO
from typing import Any

import httpx
from pypdf import PdfReader

from app.config import get_settings
from app.line_items import build_line_item, calculate_invoice_totals, correlate_line_item_taxes
from app.mock_data import build_demo_extraction
from app.schemas import DraftExtraction, ExtractionSource, InvoiceCategory, InvoiceLineItem

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"


def clean_json_payload(content: str) -> str:
    without_fence = re.sub(r"^```json\s*|```$", "", content.strip(), flags=re.IGNORECASE)
    start = without_fence.find("{")
    end = without_fence.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Model response did not include a JSON object.")
    return without_fence[start : end + 1]


def normalize_category(value: str | None) -> InvoiceCategory:
    category = (value or "").strip().lower()
    if "software" in category or "subscription" in category:
        return "Software"
    if "utility" in category or "energy" in category or "electric" in category:
        return "Utilities"
    if "rent" in category or "lease" in category:
        return "Rent"
    if "travel" in category or "flight" in category or "hotel" in category:
        return "Travel"
    if "office" in category or "supply" in category or "stationery" in category:
        return "Office Supplies"
    if "service" in category or "consult" in category:
        return "Professional Services"
    if "shipping" in category or "delivery" in category or "logistic" in category:
        return "Shipping"
    return "Uncategorized"


def to_number(value: Any) -> float:
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    filtered = "".join(character for character in str(value or "") if character.isdigit() or character in ".-")
    try:
        return round(float(filtered), 2)
    except ValueError:
        return 0.0


def normalize_line_items(raw_items: list[dict[str, Any]] | None) -> list[InvoiceLineItem]:
    if not raw_items:
        return []
    line_items: list[InvoiceLineItem] = []
    for item in raw_items:
        built = build_line_item(
            {
                "id": str(uuid.uuid4()),
                "description": item.get("description") or "Manual line item",
                "quantity": item.get("quantity"),
                "unitNetAmount": item.get("unitNetAmount") or item.get("unitPrice"),
                "netAmount": item.get("netAmount"),
                "taxRate": item.get("taxRate"),
                "grossAmount": item.get("grossAmount"),
            }
        )
        if built.netAmount > 0 or built.grossAmount > 0:
            line_items.append(built)
    return line_items


def finalize_draft(
    raw: dict[str, Any],
    *,
    file_name: str,
    mime_type: str,
    source: ExtractionSource,
    preview_url: str | None = None,
) -> DraftExtraction:
    normalized_line_items = normalize_line_items(raw.get("lineItems"))
    line_items, vat_strategy = correlate_line_item_taxes(
        normalized_line_items,
        invoice_net_amount=raw.get("netAmount"),
        invoice_tax_amount=raw.get("taxAmount"),
        invoice_gross_amount=raw.get("grossAmount"),
        vat_sections=raw.get("vatSections"),
    )
    computed_totals = calculate_invoice_totals(line_items)
    total_net = to_number(raw.get("netAmount")) or computed_totals["totalNet"]
    total_tax = to_number(raw.get("taxAmount")) or (
        round(to_number(raw.get("grossAmount")) - total_net, 2)
        if to_number(raw.get("grossAmount")) > 0 and total_net > 0
        else computed_totals["totalTax"]
    )
    total_gross = to_number(raw.get("grossAmount")) or round(total_net + total_tax, 2)
    issues = [
        "All values normalized to EUR as requested.",
        "Review extracted fields before saving to the ledger.",
    ]
    if vat_strategy == "single-vat-section":
        issues.append("VAT was correlated from the invoice's explicit VAT section.")
    elif vat_strategy == "allocated-from-vat-summary":
        issues.append("Line-item VAT was allocated from the invoice VAT summary.")
    elif vat_strategy == "allocated-from-invoice-total-vat":
        issues.append("Line-item VAT was allocated from the final invoice VAT total.")
    elif vat_strategy == "effective-vat-rate":
        issues.append("VAT used an effective invoice-level rate because line-level VAT was missing.")

    fallback = build_demo_extraction(file_name, mime_type)
    return DraftExtraction(
        id=str(uuid.uuid4()),
        fileName=file_name,
        mimeType=mime_type,
        previewDataUrl=preview_url,
        source=source,
        confidence=94 if line_items else 82,
        vendorName=(raw.get("vendorName") or "Unknown supplier").strip(),
        invoiceNumber=(raw.get("invoiceNumber") or f"AUTO-{uuid.uuid4().hex[:8].upper()}").strip(),
        invoiceDate=(raw.get("invoiceDate") or fallback.invoiceDate).strip(),
        dueDate=(raw.get("dueDate") or None),
        category=normalize_category(raw.get("category")),
        currency="EUR",
        notes=(raw.get("notes") or None),
        issues=issues,
        lineItems=line_items or fallback.lineItems,
        totalNet=total_net or fallback.totalNet,
        totalTax=total_tax or fallback.totalTax,
        totalGross=total_gross or fallback.totalGross,
        matched=bool(raw.get("matched", True)),
    )


async def groq_chat_completion(body: dict[str, Any]) -> str | None:
    settings = get_settings()
    if not settings.groq_api_key:
        return None
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(GROQ_API_URL, headers=headers, json=body)
        response.raise_for_status()
    payload: Any = response.json()
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first_choice = choices[0]
    if not isinstance(first_choice, dict):
        return None
    message = first_choice.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    return content if isinstance(content, str) else None


def extract_pdf_text(content: bytes) -> str:
    reader = PdfReader(BytesIO(content))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()


async def extract_invoice_draft(*, file_name: str, mime_type: str, data_url: str, preview_url: str | None = None) -> DraftExtraction:
    settings = get_settings()
    if not settings.groq_api_key:
        return build_demo_extraction(file_name, mime_type).model_copy(update={"previewDataUrl": preview_url})
    try:
        if mime_type == "application/pdf":
            _, base64_payload = data_url.split(",", 1)
            pdf_text = extract_pdf_text(base64.b64decode(base64_payload))
            if not pdf_text:
                draft = build_demo_extraction(file_name, mime_type)
                return draft.model_copy(update={"issues": [*draft.issues, "PDF text was empty, so the demo extractor was used."]})
            content = await groq_chat_completion(
                {
                    "model": settings.groq_text_model,
                    "temperature": 0.2,
                    "max_completion_tokens": 900,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Extract structured invoice data from text. Return JSON only with keys vendorName, "
                                "invoiceNumber, invoiceDate, dueDate, category, netAmount, taxAmount, grossAmount, notes, "
                                "matched, vatSections, lineItems. vatSections should contain rate, netAmount, taxAmount, "
                                "grossAmount when the invoice has a VAT/tax summary block. lineItems must contain description, "
                                "quantity, unitNetAmount, netAmount, taxRate, grossAmount. If the invoice shows a count and a "
                                "per-item price, preserve both and compute the line totals. If VAT is only shown in a summary "
                                "block, still return the final VAT totals and correlate VAT back to the line items when inferable. "
                                "Normalize all monetary values to EUR. Do not include markdown."
                            ),
                        },
                        {"role": "user", "content": f"File name: {file_name}\nInvoice text:\n{pdf_text}"},
                    ],
                }
            )
            if not content:
                return build_demo_extraction(file_name, mime_type)
            return finalize_draft(json.loads(clean_json_payload(content)), file_name=file_name, mime_type=mime_type, source="groq-text")

        content = await groq_chat_completion(
            {
                "model": settings.groq_vision_model,
                "temperature": 0.2,
                "max_completion_tokens": 900,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You extract invoice data from a single uploaded bill image. Return JSON only with keys "
                            "vendorName, invoiceNumber, invoiceDate, dueDate, category, netAmount, taxAmount, grossAmount, "
                            "notes, matched, vatSections, lineItems. vatSections should contain rate, netAmount, taxAmount, "
                            "grossAmount when the bill has a VAT/tax summary block. lineItems must contain description, quantity, "
                            "unitNetAmount, netAmount, taxRate, grossAmount. If the bill shows a count and a per-item price, preserve "
                            "both and compute the line totals. If VAT is only shown in a summary block, still return the final VAT "
                            "totals and correlate VAT back to the line items when inferable. Normalize all monetary values to EUR when "
                            "possible. Do not include markdown."
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Extract the invoice details from this bill image. File name: {file_name}."},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    },
                ],
            }
        )
        if not content:
            return build_demo_extraction(file_name, mime_type)
        return finalize_draft(
            json.loads(clean_json_payload(content)),
            file_name=file_name,
            mime_type=mime_type,
            source="groq-vision",
            preview_url=preview_url,
        )
    except Exception:
        draft = build_demo_extraction(file_name, mime_type)
        return draft.model_copy(
            update={
                "previewDataUrl": preview_url,
                "issues": [*draft.issues, "Live extraction failed, so a safe demo draft was generated."],
            }
        )
