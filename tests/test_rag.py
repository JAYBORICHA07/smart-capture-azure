from datetime import date

from conftest import FakeOpenAI

from smartcapture.models import Expense
from smartcapture.rag import QueryPlan, aggregate, answer_question, build_filter, parse_plan, plan_query


def test_parse_plan_validates_values():
    plan = parse_plan(
        {
            "search_text": "  ",
            "category": "Groceries",
            "merchant": "null",
            "date_from": "2026-11-01",
            "date_to": "Nov 30",
        }
    )
    assert plan == QueryPlan(
        search_text=None, category="Groceries", merchant=None, date_from="2026-11-01", date_to=None
    )
    assert parse_plan({"category": "Made up"}).category is None


def test_build_filter_escapes_and_combines():
    plan = QueryPlan(category="Food & Dining", merchant="Joe's Diner", date_from="2026-11-01", date_to="2026-11-30")
    assert build_filter(plan) == (
        "category eq 'Food & Dining' and search.ismatch('Joe''s Diner', 'merchant') and "
        "transaction_date ge 2026-11-01T00:00:00Z and transaction_date le 2026-11-30T23:59:59Z"
    )
    assert build_filter(QueryPlan(search_text="coffee")) is None
    assert build_filter(QueryPlan(needs_review=True)) == "needs_review eq true"


def test_aggregate_is_exact_and_per_currency():
    expenses = [
        Expense(total=10.10, currency="USD", category="Groceries"),
        Expense(total=20.25, currency="USD", category="Food & Dining"),
        Expense(total=5.00, currency="EUR", category="Groceries"),
        Expense(total=None, currency="USD"),
    ]
    stats = aggregate(expenses)
    assert stats["receipt_count"] == 4
    assert stats["total_by_currency"] == {"USD": 30.35, "EUR": 5.0}
    assert stats["total_by_category"]["Groceries"] == {"USD": 10.1, "EUR": 5.0}


def test_plan_query_passes_today():
    openai = FakeOpenAI([{"date_from": "2026-11-01", "date_to": "2026-11-30", "search_text": None}])
    plan = plan_query(openai, "gpt", "How much did I spend last month?", today=date(2026, 12, 9))
    assert plan.date_from == "2026-11-01" and plan.is_filtered
    assert "2026-12-09" in openai.chat_calls[0]["messages"][0]["content"]


def test_answer_includes_stats_and_sources():
    openai = FakeOpenAI(["You spent USD 30.35 across 2 receipts [1][2]."])
    expenses = [Expense(merchant="A", total=10.10, currency="USD"), Expense(merchant="B", total=20.25, currency="USD")]
    result = answer_question(openai, "gpt", "How much in November?", QueryPlan(date_from="2026-11-01"), expenses)
    assert result["statistics"]["total_by_currency"] == {"USD": 30.35}
    assert [s["merchant"] for s in result["sources"]] == ["A", "B"]
    assert '"statistics": {"receipt_count": 2' in openai.chat_calls[0]["messages"][1]["content"]
