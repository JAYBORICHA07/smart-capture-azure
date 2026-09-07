"""The Smart Capture service: wires the Azure clients into capture, list and ask operations."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import clients, rag, search_index
from .config import Settings
from .extraction import analyze_receipt
from .models import Expense
from .review import review_expense

log = logging.getLogger(__name__)

ALLOWED_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/bmp": "bmp",
    "image/tiff": "tiff",
    "image/heif": "heif",
    "application/pdf": "pdf",
}
MAX_BYTES = 4 * 1024 * 1024  # Document Intelligence free tier (F0) limit


@dataclass
class SmartCapture:
    settings: Settings
    docintel: Any
    openai: Any
    search: Any
    receipts: Any | None = None  # blob ContainerClient

    @classmethod
    def from_settings(cls, settings: Settings) -> SmartCapture:
        return cls(
            settings=settings,
            docintel=clients.document_intelligence(settings),
            openai=clients.openai(settings),
            search=clients.search(settings),
            receipts=clients.receipts_container(settings),
        )

    # ---- capture ---------------------------------------------------------------------

    def capture(self, image: bytes, content_type: str, today: date | None = None) -> Expense:
        content_type = (content_type or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_TYPES:
            raise ValueError(f"Unsupported file type '{content_type}'. Use JPEG, PNG, BMP, TIFF, HEIF or PDF.")
        if not image:
            raise ValueError("The uploaded file is empty.")
        if len(image) > MAX_BYTES:
            raise ValueError("The file is larger than 4 MB.")

        expense = analyze_receipt(self.docintel, image)  # 1. Document Intelligence
        expense = review_expense(self.openai, self.settings.chat_deployment, expense, today)  # 2. Azure OpenAI
        expense.receipt_url = self._store_image(expense.id, image, content_type)
        vector = self.embed(expense.embedding_text())  # 3. embeddings
        search_index.upsert(self.search, expense.to_search_document(vector))  # 4. AI Search
        log.info("Captured expense %s (%s, %s %s)", expense.id, expense.merchant, expense.currency, expense.total)
        return expense

    def _store_image(self, expense_id: str, image: bytes, content_type: str) -> str | None:
        if self.receipts is None:
            return None
        from azure.storage.blob import ContentSettings

        blob = self.receipts.upload_blob(
            name=f"{expense_id}.{ALLOWED_TYPES[content_type]}",
            data=image,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
        return blob.url

    def embed(self, text: str) -> list[float]:
        response = self.openai.embeddings.create(model=self.settings.embedding_deployment, input=text)
        return list(response.data[0].embedding)

    # ---- read --------------------------------------------------------------------------

    def list_expenses(self, top: int = 50) -> list[Expense]:
        docs = search_index.hybrid_search(
            self.search, None, None, top=top, order_by=["transaction_date desc", "created_at desc"]
        )
        return [Expense.from_search_document(d) for d in docs]

    def get_expense(self, expense_id: str) -> Expense | None:
        doc = search_index.get_document(self.search, expense_id)
        return Expense.from_search_document(doc) if doc else None

    def ask(self, question: str, today: date | None = None) -> dict[str, Any]:
        question = (question or "").strip()
        if not question:
            raise ValueError("Ask a question, e.g. 'How much did I spend on food last month?'")
        if len(question) > 500:
            raise ValueError("Please keep questions under 500 characters.")

        plan = rag.plan_query(self.openai, self.settings.chat_deployment, question, today)
        query_text = plan.search_text or (None if plan.is_filtered else question)
        vector = self.embed(query_text) if query_text else None
        docs = search_index.hybrid_search(
            self.search,
            query_text,
            vector,
            filter=rag.build_filter(plan),
            # Filtered questions need every matching receipt so totals are exact. With a
            # filter, k-NN over the vector field returns all matching documents (up to `top`),
            # ranked so the most relevant receipts come first in the model's context.
            top=1000 if plan.is_filtered else 8,
        )
        expenses = [Expense.from_search_document(d) for d in docs]
        return rag.answer_question(self.openai, self.settings.chat_deployment, question, plan, expenses)
