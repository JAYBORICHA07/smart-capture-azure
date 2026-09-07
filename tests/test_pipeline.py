from datetime import date
from types import SimpleNamespace

import pytest
from azure.ai.documentintelligence.models import AnalyzedDocument, AnalyzeResult, CurrencyValue, DocumentField
from conftest import FakeOpenAI

from smartcapture.config import Settings
from smartcapture.pipeline import SmartCapture
from smartcapture.search_index import build_index


class FakeDocIntel:
    def __init__(self, result: AnalyzeResult):
        self.result = result
        self.calls = []

    def begin_analyze_document(self, model_id, body, **kwargs):
        self.calls.append((model_id, body.read(), kwargs))
        return SimpleNamespace(result=lambda: self.result)


def receipt() -> AnalyzeResult:
    fields = {
        "MerchantName": DocumentField(type="string", value_string="GREENLEAF MARKET"),
        "TransactionDate": DocumentField(type="date", value_date=date(2026, 11, 22)),
        "Total": DocumentField(type="currency", value_currency=CurrencyValue(amount=28.10, currency_code="USD")),
    }
    return AnalyzeResult(
        content="GREENLEAF", documents=[AnalyzedDocument(doc_type="receipt", fields=fields, confidence=0.9)]
    )


def make_app(openai, search):
    return SmartCapture(settings=Settings(), docintel=FakeDocIntel(receipt()), openai=openai, search=search)


def test_capture_runs_full_pipeline(fake_search):
    openai = FakeOpenAI(
        [
            {
                "category": "Groceries",
                "subcategory": "Supermarket",
                "merchant": "Greenleaf Market",
                "summary": "Weekly groceries.",
                "issues": [],
                "plausible": True,
            }
        ]
    )
    app = make_app(openai, fake_search)

    e = app.capture(b"\x89PNG...", "image/png", today=date(2026, 12, 1))

    assert app.docintel.calls[0][0] == "prebuilt-receipt"
    assert e.category == "Groceries" and e.merchant == "Greenleaf Market" and e.needs_review is False
    stored = fake_search.docs[e.id]
    assert stored["transaction_date"] == "2026-11-22T00:00:00Z"
    assert len(stored["content_vector"]) == 8
    assert "Greenleaf Market" in openai.embedding_calls[0]

    listed = app.list_expenses()
    assert [x.id for x in listed] == [e.id]
    assert app.get_expense(e.id).merchant == "Greenleaf Market"
    assert app.get_expense("missing") is None


@pytest.mark.parametrize(
    ("data", "content_type", "message"),
    [
        (b"x", "text/plain", "Unsupported"),
        (b"", "image/png", "empty"),
        (b"x" * (4 * 1024 * 1024 + 1), "image/jpeg", "4 MB"),
    ],
)
def test_capture_validates_upload(fake_search, data, content_type, message):
    with pytest.raises(ValueError, match=message):
        make_app(FakeOpenAI(), fake_search).capture(data, content_type)


def test_ask_filtered_question_retrieves_everything(fake_search):
    openai = FakeOpenAI(
        [{"category": "Groceries", "date_from": "2026-11-01", "date_to": "2026-11-30"}, "USD 28.10 [1]."]
    )
    app = make_app(openai, fake_search)
    result = app.ask("How much on groceries in November?")
    query = fake_search.queries[-1]
    assert query["top"] == 1000
    assert query["filter"].startswith("category eq 'Groceries'")
    assert query["vector_queries"] is None  # pure filter question: no vector needed
    assert result["answer"] == "USD 28.10 [1]."


def test_ask_open_question_uses_hybrid_search(fake_search):
    openai = FakeOpenAI([{"search_text": "coffee"}, "No coffee receipts found."])
    make_app(openai, fake_search).ask("When did I last buy coffee?")
    query = fake_search.queries[-1]
    assert query["search_text"] == "coffee" and query["top"] == 8 and query["filter"] is None
    assert query["vector_queries"][0].fields == "content_vector"


def test_index_schema():
    index = build_index("expenses", 1536)
    fields = {f.name: f for f in index.fields}
    assert fields["id"].key is True
    assert fields["content_vector"].vector_search_dimensions == 1536
    assert fields["transaction_date"].filterable and fields["category"].filterable
