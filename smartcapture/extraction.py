"""Field extraction with the Azure AI Document Intelligence prebuilt receipt model."""

from __future__ import annotations

import io
from datetime import date
from typing import Any

from .models import Expense, LineItem

RECEIPT_MODEL = "prebuilt-receipt"


class ExtractionError(ValueError):
    """The image could not be read as a receipt."""


def analyze_receipt(client: Any, image: bytes) -> Expense:
    """Send the image to Document Intelligence and map the result to an Expense."""
    poller = client.begin_analyze_document(RECEIPT_MODEL, io.BytesIO(image), content_type="application/octet-stream")
    return expense_from_result(poller.result())


def expense_from_result(result: Any) -> Expense:
    documents = getattr(result, "documents", None) or []
    if not documents:
        raise ExtractionError("No receipt was detected in the image.")
    doc = documents[0]
    fields = doc.fields or {}

    total, currency = _amount(fields.get("Total"))
    subtotal, sub_currency = _amount(fields.get("Subtotal"))
    tax, _ = _amount(fields.get("TotalTax"))
    tip, _ = _amount(fields.get("Tip"))

    tx_date = _value(fields.get("TransactionDate"))
    if isinstance(tx_date, date):
        tx_date = tx_date.isoformat()
    elif tx_date is not None:
        tx_date = None  # unparsed strings are left for the reviewer to flag

    return Expense(
        merchant=_text(fields.get("MerchantName")),
        merchant_address=_text(fields.get("MerchantAddress")),
        transaction_date=tx_date,
        total=total,
        subtotal=subtotal,
        tax=tax,
        tip=tip,
        currency=currency or sub_currency,
        items=_items(fields.get("Items")),
        raw_text=(getattr(result, "content", "") or "")[:8000],
        confidence=round(float(doc.confidence or 0.0), 3),
    )


# ---- helpers -------------------------------------------------------------------

_VALUE_ATTR = {
    "string": "value_string",
    "date": "value_date",
    "time": "value_time",
    "number": "value_number",
    "integer": "value_integer",
    "currency": "value_currency",
    "array": "value_array",
    "object": "value_object",
    "phoneNumber": "value_phone_number",
    "countryRegion": "value_country_region",
    "address": "value_address",
    "boolean": "value_boolean",
}


def _type(field: Any) -> str:
    t = getattr(field, "type", "")
    return str(getattr(t, "value", t))  # DocumentFieldType enum or plain string


def _value(field: Any) -> Any:
    if field is None:
        return None
    attr = _VALUE_ATTR.get(_type(field))
    value = getattr(field, attr, None) if attr else None
    return value if value is not None else getattr(field, "content", None)


def _text(field: Any) -> str | None:
    if field is None:
        return None
    # Addresses are structured; their raw content reads better than the parts.
    if _type(field) == "address":
        content = getattr(field, "content", None)
        return " ".join(content.split()) if content else None
    value = _value(field)
    return " ".join(str(value).split()) if value is not None else None


def _amount(field: Any) -> tuple[float | None, str | None]:
    value = _value(field)
    if value is None:
        return None, None
    if hasattr(value, "amount"):  # CurrencyValue
        return float(value.amount), getattr(value, "currency_code", None)
    try:
        return float(value), None
    except (TypeError, ValueError):
        return None, None


def _items(field: Any) -> list[LineItem]:
    items: list[LineItem] = []
    for entry in _value(field) or []:
        obj = _value(entry) or {}
        if not isinstance(obj, dict):
            continue
        description = _text(obj.get("Description")) or "Item"
        quantity = _value(obj.get("Quantity"))
        amount, _ = _amount(obj.get("TotalPrice"))
        if amount is None:
            price, _ = _amount(obj.get("Price"))
            if price is not None:
                amount = price * float(quantity or 1)
        items.append(
            LineItem(
                description=description,
                quantity=float(quantity) if isinstance(quantity, (int, float)) else None,
                amount=round(amount, 2) if amount is not None else None,
            )
        )
    return items
