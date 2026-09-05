from datetime import date

from conftest import FakeOpenAI

from smartcapture.models import Expense, LineItem
from smartcapture.review import review_expense, rule_checks

TODAY = date(2026, 12, 1)


def good_expense(**overrides) -> Expense:
    base = dict(
        merchant="BLUE BEAN COFFEE #0142",
        transaction_date="2026-11-18",
        subtotal=14.20,
        tax=1.22,
        tip=2.00,
        total=17.42,
        items=[LineItem("Oat Latte", amount=5.75), LineItem("Muffin", amount=3.95), LineItem("Cold Brew", amount=4.50)],
        confidence=0.95,
    )
    base.update(overrides)
    return Expense(**base)


def test_consistent_receipt_has_no_issues():
    assert rule_checks(good_expense(), TODAY) == ([], [])


def test_rules_flag_problems():
    errors, warnings = rule_checks(
        good_expense(total=None, transaction_date="2027-01-05", merchant=None, confidence=0.4), TODAY
    )
    assert any("Total" in e for e in errors)
    assert any("future" in e for e in errors)
    assert any("Merchant" in w for w in warnings)
    assert any("confidence" in w for w in warnings)


def test_rules_flag_arithmetic_mismatch():
    _, warnings = rule_checks(good_expense(total=25.00), TODAY)
    assert any("does not match total" in w for w in warnings)
    _, warnings = rule_checks(good_expense(items=[LineItem("Latte", amount=3.00)]), TODAY)
    assert any("Line items add up to 3.00" in w for w in warnings)


def test_llm_review_categorises_and_cleans_up():
    openai = FakeOpenAI(
        [
            {
                "category": "Food & Dining",
                "subcategory": "Coffee shop",
                "merchant": "Blue Bean Coffee",
                "currency": "usd",
                "summary": "Coffee and a muffin.",
                "issues": [],
                "plausible": True,
            }
        ]
    )
    e = review_expense(openai, "gpt-5-mini", good_expense(), TODAY)
    assert (e.category, e.subcategory, e.merchant, e.currency) == (
        "Food & Dining",
        "Coffee shop",
        "Blue Bean Coffee",
        "USD",
    )
    assert e.needs_review is False and e.issues == []
    assert openai.chat_calls[0]["response_format"] == {"type": "json_object"}


def test_unknown_category_falls_back_and_implausible_needs_review():
    openai = FakeOpenAI([{"category": "Crypto", "issues": ["Total looks edited"], "plausible": False}])
    e = review_expense(openai, "gpt-5-mini", good_expense(currency="EUR"), TODAY)
    assert e.category == "Other"
    assert e.currency == "EUR"  # extracted value is kept
    assert e.needs_review is True
    assert "Total looks edited" in e.issues


def test_model_failure_still_returns_expense():
    openai = FakeOpenAI([RuntimeError("rate limited")])
    e = review_expense(openai, "gpt-5-mini", good_expense(), TODAY)
    assert e.category == "Other"
    assert e.needs_review is True
