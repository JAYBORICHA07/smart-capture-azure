from datetime import date

import pytest
from azure.ai.documentintelligence.models import AnalyzedDocument, AnalyzeResult, CurrencyValue, DocumentField

from smartcapture.extraction import ExtractionError, expense_from_result


def money(amount: float, code: str | None = "USD") -> DocumentField:
    return DocumentField(
        type="currency", value_currency=CurrencyValue(amount=amount, currency_code=code), confidence=0.9
    )


def text(value: str) -> DocumentField:
    return DocumentField(type="string", value_string=value, confidence=0.95)


def item(description: str, total: float | None = None, qty: float | None = None, price: float | None = None):
    fields = {"Description": text(description)}
    if total is not None:
        fields["TotalPrice"] = money(total)
    if qty is not None:
        fields["Quantity"] = DocumentField(type="number", value_number=qty)
    if price is not None:
        fields["Price"] = money(price)
    return DocumentField(type="object", value_object=fields)


def receipt_result(fields: dict, confidence: float = 0.93, content: str = "OCR TEXT") -> AnalyzeResult:
    doc = AnalyzedDocument(doc_type="receipt.retailMeal", fields=fields, confidence=confidence)
    return AnalyzeResult(model_id="prebuilt-receipt", content=content, documents=[doc])


def test_maps_prebuilt_receipt_fields():
    result = receipt_result(
        {
            "MerchantName": text("BLUE BEAN COFFEE   #0142"),
            "MerchantAddress": DocumentField(type="address", content="221 Market Street\nSan Francisco, CA"),
            "TransactionDate": DocumentField(type="date", value_date=date(2026, 11, 18)),
            "Subtotal": money(14.20),
            "TotalTax": money(1.22),
            "Tip": money(2.00),
            "Total": money(17.42),
            "Items": DocumentField(
                type="array",
                value_array=[item("Oat Latte", 5.75), item("Muffin", 3.95), item("Cold Brew", qty=2, price=2.25)],
            ),
        }
    )

    e = expense_from_result(result)

    assert e.merchant == "BLUE BEAN COFFEE #0142"
    assert e.merchant_address == "221 Market Street San Francisco, CA"
    assert e.transaction_date == "2026-11-18"
    assert (e.subtotal, e.tax, e.tip, e.total, e.currency) == (14.20, 1.22, 2.00, 17.42, "USD")
    assert [(i.description, i.amount) for i in e.items] == [("Oat Latte", 5.75), ("Muffin", 3.95), ("Cold Brew", 4.5)]
    assert e.items[2].quantity == 2
    assert e.confidence == 0.93
    assert e.raw_text == "OCR TEXT"


def test_missing_fields_are_none():
    e = expense_from_result(receipt_result({"Total": DocumentField(type="number", value_number=9.5)}))
    assert e.total == 9.5
    assert e.merchant is None and e.transaction_date is None and e.currency is None
    assert e.items == []


def test_no_document_raises():
    with pytest.raises(ExtractionError):
        expense_from_result(AnalyzeResult(model_id="prebuilt-receipt", content="", documents=[]))
