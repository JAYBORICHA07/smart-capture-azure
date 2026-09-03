"""Domain model for a captured expense and its mapping to the search index."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class LineItem:
    description: str
    quantity: float | None = None
    amount: float | None = None


@dataclass
class Expense:
    # Extracted by Document Intelligence
    merchant: str | None = None
    merchant_address: str | None = None
    transaction_date: str | None = None  # ISO date, e.g. "2026-11-03"
    total: float | None = None
    subtotal: float | None = None
    tax: float | None = None
    tip: float | None = None
    currency: str | None = None
    items: list[LineItem] = field(default_factory=list)
    raw_text: str = ""
    confidence: float = 0.0
    # Added by the review step (rules + Azure OpenAI)
    category: str = "Other"
    subcategory: str | None = None
    summary: str | None = None
    issues: list[str] = field(default_factory=list)
    needs_review: bool = False
    # Bookkeeping
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    receipt_url: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("raw_text", None)
        return d

    def embedding_text(self) -> str:
        """Compact text that represents the expense for vector search."""
        items = "; ".join(i.description for i in self.items[:20])
        parts = [
            f"Merchant: {self.merchant or 'unknown'}",
            f"Date: {self.transaction_date or 'unknown'}",
            f"Category: {self.category}" + (f" / {self.subcategory}" if self.subcategory else ""),
            f"Total: {self.currency or ''} {self.total if self.total is not None else 'unknown'}".strip(),
            f"Items: {items}" if items else "",
            f"Summary: {self.summary}" if self.summary else "",
        ]
        return "\n".join(p for p in parts if p)

    # ---- Azure AI Search mapping -------------------------------------------------

    def to_search_document(self, vector: list[float] | None) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "id": self.id,
            "merchant": self.merchant,
            "merchant_address": self.merchant_address,
            # Edm.DateTimeOffset needs a full timestamp.
            "transaction_date": f"{self.transaction_date}T00:00:00Z" if self.transaction_date else None,
            "total": self.total,
            "subtotal": self.subtotal,
            "tax": self.tax,
            "tip": self.tip,
            "currency": self.currency,
            "category": self.category,
            "subcategory": self.subcategory,
            "summary": self.summary,
            "items_text": "\n".join(i.description for i in self.items),
            "items_json": json.dumps([asdict(i) for i in self.items]),
            "issues": self.issues,
            "needs_review": self.needs_review,
            "confidence": self.confidence,
            "content": self.raw_text[:8000],
            "receipt_url": self.receipt_url,
            "created_at": self.created_at,
        }
        if vector is not None:
            doc["content_vector"] = vector
        return doc

    @classmethod
    def from_search_document(cls, doc: dict[str, Any]) -> Expense:
        date = doc.get("transaction_date")
        if isinstance(date, datetime):
            date = date.date().isoformat()
        elif isinstance(date, str):
            date = date[:10]
        items = [LineItem(**i) for i in json.loads(doc.get("items_json") or "[]")]
        created = doc.get("created_at")
        if isinstance(created, datetime):
            created = created.isoformat(timespec="seconds")
        return cls(
            id=doc["id"],
            merchant=doc.get("merchant"),
            merchant_address=doc.get("merchant_address"),
            transaction_date=date,
            total=doc.get("total"),
            subtotal=doc.get("subtotal"),
            tax=doc.get("tax"),
            tip=doc.get("tip"),
            currency=doc.get("currency"),
            items=items,
            raw_text=doc.get("content") or "",
            confidence=doc.get("confidence") or 0.0,
            category=doc.get("category") or "Other",
            subcategory=doc.get("subcategory"),
            summary=doc.get("summary"),
            issues=list(doc.get("issues") or []),
            needs_review=bool(doc.get("needs_review")),
            receipt_url=doc.get("receipt_url"),
            created_at=created or "",
        )
