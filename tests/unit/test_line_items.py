from __future__ import annotations

from app.line_items import (
    build_line_item,
    calculate_invoice_totals,
    correlate_line_item_taxes,
    normalize_quantity,
)


def test_build_line_item_computes_net_and_gross_totals() -> None:
    item = build_line_item(
        {
            "description": "Seat license",
            "quantity": "2",
            "unitNetAmount": "120.00",
            "taxRate": "21",
        }
    )

    assert item.quantity == 2
    assert item.netAmount == 240
    assert item.grossAmount == 290.4


def test_normalize_quantity_defaults_to_one_for_invalid_values() -> None:
    assert normalize_quantity(0) == 1
    assert normalize_quantity("-4") == 1
    assert normalize_quantity("1.250") == 1.25


def test_correlate_line_item_taxes_allocates_invoice_tax_to_missing_line_rates() -> None:
    base_items = [
        build_line_item({"description": "Subscription", "quantity": 1, "netAmount": 100, "taxRate": 0}),
        build_line_item({"description": "Support", "quantity": 1, "netAmount": 50, "taxRate": 0}),
    ]

    correlated, strategy = correlate_line_item_taxes(
        base_items,
        invoice_net_amount=150,
        invoice_tax_amount=31.5,
        invoice_gross_amount=181.5,
    )
    totals = calculate_invoice_totals(correlated)

    assert strategy == "allocated-from-invoice-total-vat"
    assert all(item.taxRate > 0 for item in correlated)
    assert totals == {"totalNet": 150, "totalTax": 31.5, "totalGross": 181.5}
