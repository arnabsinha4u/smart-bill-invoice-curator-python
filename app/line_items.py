from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.dates import normalize_date_only, normalize_iso_datetime
from app.schemas import DraftExtraction, InvoiceLineItem, InvoiceRecord


def round_value(value: float, digits: int = 2) -> float:
    return round(value, digits)


def to_number(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return 0.0
    filtered = "".join(character for character in str(value) if character.isdigit() or character in ".-")
    try:
        return float(filtered)
    except ValueError:
        return 0.0


def normalize_quantity(value: Any) -> float:
    parsed = to_number(value)
    if parsed <= 0:
        return 1.0
    return round_value(parsed, 3)


def build_line_item(values: dict[str, Any]) -> InvoiceLineItem:
    quantity = normalize_quantity(values.get("quantity"))
    tax_rate = round_value(to_number(values.get("taxRate")))
    explicit_net = to_number(values.get("netAmount"))
    explicit_unit_net = to_number(values.get("unitNetAmount"))
    explicit_gross = to_number(values.get("grossAmount"))

    if explicit_unit_net > 0:
        unit_net_amount = explicit_unit_net
    elif explicit_net > 0:
        unit_net_amount = explicit_net / quantity
    elif explicit_gross > 0:
        unit_net_amount = explicit_gross / quantity / (1 + tax_rate / 100)
    else:
        unit_net_amount = 0.0

    unit_net_amount = round_value(unit_net_amount)
    net_amount = round_value(explicit_net if explicit_net > 0 else unit_net_amount * quantity)
    gross_amount = round_value(explicit_gross if explicit_gross > 0 else net_amount * (1 + tax_rate / 100))

    return InvoiceLineItem(
        id=str(values.get("id") or uuid.uuid4()),
        description=str(values.get("description") or "Manual line item").strip(),
        quantity=quantity,
        unitNetAmount=unit_net_amount,
        netAmount=net_amount,
        taxRate=tax_rate,
        grossAmount=gross_amount,
    )


def calculate_invoice_totals(line_items: list[InvoiceLineItem]) -> dict[str, float]:
    total_net = round_value(sum(item.netAmount for item in line_items))
    total_gross = round_value(sum(item.grossAmount for item in line_items))
    return {
        "totalNet": total_net,
        "totalGross": total_gross,
        "totalTax": round_value(total_gross - total_net),
    }


def get_unit_gross_amount(line_item: InvoiceLineItem) -> float:
    return round_value(line_item.grossAmount / (line_item.quantity or 1))


@dataclass(frozen=True)
class VatSectionSummary:
    total_net: float
    total_tax: float
    total_gross: float
    rates: list[float]


def summarize_vat_sections(vat_sections: list[dict[str, Any]] | None) -> VatSectionSummary | None:
    if not vat_sections:
        return None
    total_net = 0.0
    total_tax = 0.0
    total_gross = 0.0
    rates: list[float] = []
    for section in vat_sections:
        rate = round_value(to_number(section.get("rate")))
        net_amount = round_value(to_number(section.get("netAmount")))
        tax_amount = round_value(to_number(section.get("taxAmount")))
        gross_amount = round_value(to_number(section.get("grossAmount")) or (net_amount + tax_amount))
        total_net = round_value(total_net + net_amount)
        total_tax = round_value(total_tax + tax_amount)
        total_gross = round_value(total_gross + gross_amount)
        if rate > 0:
            rates.append(rate)
    return VatSectionSummary(total_net=total_net, total_tax=total_tax, total_gross=total_gross, rates=rates)


def correlate_line_item_taxes(
    line_items: list[InvoiceLineItem],
    *,
    invoice_net_amount: Any = None,
    invoice_tax_amount: Any = None,
    invoice_gross_amount: Any = None,
    vat_sections: list[dict[str, Any]] | None = None,
) -> tuple[list[InvoiceLineItem], str | None]:
    normalized_items = [build_line_item(item.model_dump()) for item in line_items]
    summary = summarize_vat_sections(vat_sections)
    totals = calculate_invoice_totals(normalized_items)
    invoice_net = round_value(to_number(invoice_net_amount) or (summary.total_net if summary else 0) or totals["totalNet"])
    invoice_tax = round_value(
        to_number(invoice_tax_amount)
        or (summary.total_tax if summary else 0)
        or ((to_number(invoice_gross_amount) - invoice_net) if to_number(invoice_gross_amount) > 0 and invoice_net > 0 else totals["totalTax"])
    )
    unknown_indices = [index for index, item in enumerate(normalized_items) if item.taxRate <= 0.001]
    direct_rates = [rate for rate in (summary.rates if summary else []) if rate > 0]

    if not unknown_indices:
        return normalized_items, None

    if len(direct_rates) == 1:
        vat_rate = direct_rates[0]
        return [
            build_line_item({**item.model_dump(), "taxRate": vat_rate, "grossAmount": None})
            if index in unknown_indices
            else item
            for index, item in enumerate(normalized_items)
        ], "single-vat-section"

    known_tax = round_value(sum(item.grossAmount - item.netAmount for item in normalized_items if item.taxRate > 0.001))
    remaining_tax = round_value(invoice_tax - known_tax)
    unknown_net = round_value(sum(item.netAmount for index, item in enumerate(normalized_items) if index in unknown_indices))

    if remaining_tax > 0 and unknown_net > 0:
        allocated_tax = 0.0
        correlated: list[InvoiceLineItem] = []
        last_unknown = unknown_indices[-1]
        for index, item in enumerate(normalized_items):
            if index not in unknown_indices:
                correlated.append(item)
                continue
            if index == last_unknown:
                item_tax = round_value(remaining_tax - allocated_tax)
            else:
                item_tax = round_value((item.netAmount / unknown_net) * remaining_tax)
            allocated_tax = round_value(allocated_tax + item_tax)
            correlated.append(
                build_line_item(
                    {
                        **item.model_dump(),
                        "taxRate": round_value((item_tax / item.netAmount) * 100, 2) if item.netAmount > 0 else 0,
                        "grossAmount": round_value(item.netAmount + item_tax),
                    }
                )
            )
        return correlated, "allocated-from-vat-summary" if direct_rates else "allocated-from-invoice-total-vat"

    effective_rate = round_value((invoice_tax / invoice_net) * 100, 2) if invoice_net > 0 and invoice_tax > 0 else 0
    if effective_rate > 0:
        return [
            build_line_item({**item.model_dump(), "taxRate": effective_rate, "grossAmount": None})
            if index in unknown_indices
            else item
            for index, item in enumerate(normalized_items)
        ], "effective-vat-rate"

    return normalized_items, None


def normalize_line_items(line_items: Sequence[dict[str, Any] | InvoiceLineItem]) -> list[InvoiceLineItem]:
    normalized: list[InvoiceLineItem] = []
    for item in line_items:
        if isinstance(item, InvoiceLineItem):
            normalized.append(build_line_item(item.model_dump()))
        else:
            normalized.append(build_line_item(item))
    return normalized


def normalize_invoice_record(invoice: InvoiceRecord) -> InvoiceRecord:
    line_items = normalize_line_items(invoice.lineItems)
    invoice_date = normalize_date_only(invoice.invoiceDate) or normalize_date_only(invoice.createdAt) or ""
    due_date = normalize_date_only(invoice.dueDate)
    created_at = normalize_iso_datetime(invoice.createdAt) or f"{invoice_date}T00:00:00Z"
    updated_at = normalize_iso_datetime(invoice.updatedAt) or created_at
    return invoice.model_copy(
        update={
            "invoiceDate": invoice_date,
            "dueDate": due_date,
            "lineItems": line_items,
            "createdAt": created_at,
            "updatedAt": updated_at,
        }
    )


def normalize_draft_extraction(draft: DraftExtraction) -> DraftExtraction:
    line_items = normalize_line_items(draft.lineItems)
    totals = calculate_invoice_totals(line_items)
    return draft.model_copy(
        update={
            "invoiceDate": normalize_date_only(draft.invoiceDate) or "",
            "dueDate": normalize_date_only(draft.dueDate),
            "lineItems": line_items,
            **totals,
        }
    )
