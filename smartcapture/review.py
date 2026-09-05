"""Validation and categorisation: deterministic rules plus an Azure OpenAI review."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

from .models import Expense

log = logging.getLogger(__name__)

CATEGORIES = [
    "Food & Dining",
    "Groceries",
    "Transport",
    "Fuel",
    "Travel & Lodging",
    "Shopping",
    "Utilities & Bills",
    "Health & Pharmacy",
    "Entertainment",
    "Office & Software",
    "Other",
]

LOW_CONFIDENCE = 0.6


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.05, 0.01 * max(abs(a), abs(b)))


def rule_checks(expense: Expense, today: date | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors make the expense need review."""
    today = today or date.today()
    errors: list[str] = []
    warnings: list[str] = []

    if expense.total is None:
        errors.append("Total amount could not be read.")
    elif expense.total <= 0:
        errors.append(f"Total amount {expense.total} is not positive.")
    if not expense.merchant:
        warnings.append("Merchant name is missing.")
    if not expense.transaction_date:
        warnings.append("Transaction date is missing.")
    else:
        d = date.fromisoformat(expense.transaction_date)
        if d > today + timedelta(days=1):
            errors.append(f"Transaction date {d} is in the future.")
        elif d < today - timedelta(days=3 * 365):
            warnings.append(f"Transaction date {d} is more than three years old.")

    if expense.total is not None and expense.subtotal is not None:
        expected = expense.subtotal + (expense.tax or 0) + (expense.tip or 0)
        if not _close(expected, expense.total):
            warnings.append(f"Subtotal + tax + tip ({expected:.2f}) does not match total ({expense.total:.2f}).")

    amounts = [i.amount for i in expense.items if i.amount is not None]
    if amounts:
        items_sum = sum(amounts)
        target = expense.subtotal if expense.subtotal is not None else expense.total
        if target is not None and not _close(items_sum, target) and not _close(items_sum, expense.total or -1):
            warnings.append(f"Line items add up to {items_sum:.2f}, receipt says {target:.2f}.")

    if expense.confidence and expense.confidence < LOW_CONFIDENCE:
        warnings.append(f"Low OCR confidence ({expense.confidence:.0%}); the photo may be blurry.")

    return errors, warnings


SYSTEM_PROMPT = f"""You review expense receipts that were read by OCR.
Return a JSON object with exactly these keys:
- "category": one of {json.dumps(CATEGORIES)}
- "subcategory": a short specific label, e.g. "Coffee shop", "Taxi", "Pharmacy"
- "merchant": the merchant name cleaned up for display (no store numbers or OCR noise), or null
- "currency": ISO 4217 code if it is clear from the receipt (symbols, address, tax names), else null
- "summary": one short sentence describing the purchase
- "issues": a list of short strings for anything that looks wrong or suspicious
  (e.g. OCR misreads, duplicated lines, a total that does not fit the items). Empty list if none.
- "plausible": true if this looks like a genuine, coherent receipt, else false
Only use information present in the input. Do not invent amounts."""


def llm_review(client: Any, deployment: str, expense: Expense) -> dict[str, Any]:
    payload = {
        "merchant": expense.merchant,
        "address": expense.merchant_address,
        "date": expense.transaction_date,
        "total": expense.total,
        "subtotal": expense.subtotal,
        "tax": expense.tax,
        "tip": expense.tip,
        "currency": expense.currency,
        "items": [vars(i) for i in expense.items[:40]],
        "ocr_text": expense.raw_text[:3000],
    }
    response = client.chat.completions.create(
        model=deployment,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    )
    return json.loads(response.choices[0].message.content or "{}")


def apply_review(expense: Expense, review: dict[str, Any], errors: list[str], warnings: list[str]) -> Expense:
    category = review.get("category")
    expense.category = category if category in CATEGORIES else "Other"
    expense.subcategory = _clean(review.get("subcategory"))
    expense.summary = _clean(review.get("summary"))
    if _clean(review.get("merchant")):
        expense.merchant = _clean(review["merchant"])
    currency = _clean(review.get("currency"))
    if not expense.currency and currency and len(currency) == 3:
        expense.currency = currency.upper()

    llm_issues = [str(i) for i in review.get("issues") or [] if str(i).strip()]
    expense.issues = errors + warnings + llm_issues
    expense.needs_review = bool(errors) or review.get("plausible") is False
    return expense


def review_expense(client: Any, deployment: str, expense: Expense, today: date | None = None) -> Expense:
    errors, warnings = rule_checks(expense, today)
    try:
        review = llm_review(client, deployment, expense)
    except Exception:  # keep the capture even if the model call fails
        log.exception("Azure OpenAI review failed")
        review = {"issues": ["Automatic categorisation failed; please review."], "plausible": False}
    return apply_review(expense, review, errors, warnings)


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
