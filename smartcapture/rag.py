"""Question answering over past expenses (retrieval-augmented generation).

Pure top-k RAG is bad at questions like "how much did I spend on groceries in November?",
because the answer needs *every* matching receipt, not the five most similar ones. So this
module works in three steps:

1. Plan: Azure OpenAI turns the question into a structured query (search text, category,
   merchant, date range).
2. Retrieve: the plan becomes an OData filter plus a hybrid keyword + vector query against
   Azure AI Search. Filtered questions pull all matching rows; open questions take the top hits.
3. Answer: totals are computed in Python (LLMs are unreliable at arithmetic) and passed to the
   model together with the retrieved receipts, which it cites as [1], [2], ...
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from .models import Expense
from .review import CATEGORIES


@dataclass
class QueryPlan:
    search_text: str | None = None
    category: str | None = None
    merchant: str | None = None
    date_from: str | None = None  # inclusive ISO date
    date_to: str | None = None  # inclusive ISO date
    needs_review: bool = False

    @property
    def is_filtered(self) -> bool:
        return any([self.category, self.merchant, self.date_from, self.date_to, self.needs_review])


PLAN_PROMPT = """You convert a question about personal expenses into a search plan.
Today is {today}. Return a JSON object with keys:
- "search_text": keywords for full-text search over merchants, items and summaries, or null
  when the question is about totals over a filter (e.g. "how much did I spend last month")
- "category": one of {categories} if the question is clearly about one, else null
- "merchant": a merchant name if the question names one, else null
- "date_from", "date_to": inclusive ISO dates (YYYY-MM-DD) if the question has a time range, else null
- "needs_review": true only if the question asks about flagged, suspicious or problematic receipts
Resolve relative dates such as "last month" or "this year" against today."""


def plan_query(client: Any, deployment: str, question: str, today: date | None = None) -> QueryPlan:
    today = today or date.today()
    response = client.chat.completions.create(
        model=deployment,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": PLAN_PROMPT.format(today=today.isoformat(), categories=json.dumps(CATEGORIES)),
            },
            {"role": "user", "content": question},
        ],
    )
    raw = json.loads(response.choices[0].message.content or "{}")
    return parse_plan(raw)


def parse_plan(raw: dict[str, Any]) -> QueryPlan:
    def text(key: str) -> str | None:
        v = raw.get(key)
        s = str(v).strip() if v is not None else ""
        return s if s and s.lower() != "null" else None

    def iso(key: str) -> str | None:
        v = text(key)
        try:
            return date.fromisoformat(v).isoformat() if v else None
        except ValueError:
            return None

    category = text("category")
    return QueryPlan(
        search_text=text("search_text"),
        category=category if category in CATEGORIES else None,
        merchant=text("merchant"),
        date_from=iso("date_from"),
        date_to=iso("date_to"),
        needs_review=raw.get("needs_review") is True,
    )


def _odata_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_filter(plan: QueryPlan) -> str | None:
    clauses = []
    if plan.category:
        clauses.append(f"category eq {_odata_str(plan.category)}")
    if plan.merchant:
        # search.ismatch gives forgiving, case-insensitive matching on the merchant field.
        clauses.append(f"search.ismatch({_odata_str(plan.merchant)}, 'merchant')")
    if plan.date_from:
        clauses.append(f"transaction_date ge {plan.date_from}T00:00:00Z")
    if plan.date_to:
        clauses.append(f"transaction_date le {plan.date_to}T23:59:59Z")
    if plan.needs_review:
        clauses.append("needs_review eq true")
    return " and ".join(clauses) or None


def aggregate(expenses: list[Expense]) -> dict[str, Any]:
    by_currency: dict[str, float] = defaultdict(float)
    by_category: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for e in expenses:
        if e.total is None:
            continue
        cur = e.currency or "UNKNOWN"
        by_currency[cur] += e.total
        by_category[e.category][cur] += e.total
    return {
        "receipt_count": len(expenses),
        "total_by_currency": {k: round(v, 2) for k, v in by_currency.items()},
        "total_by_category": {c: {k: round(v, 2) for k, v in d.items()} for c, d in by_category.items()},
    }


ANSWER_PROMPT = """You answer questions about the user's own expenses.
Use only the receipts and the computed statistics provided.
- For totals and counts, use the numbers in "statistics"; they were computed exactly over all
  matching receipts. Do not add numbers up yourself.
- Cite receipts you rely on with their bracketed number, e.g. [2].
- If the data does not answer the question, say so plainly.
Keep the answer short: two to four sentences, suitable for reading aloud."""

MAX_CONTEXT_RECEIPTS = 30


def answer_question(
    client: Any, deployment: str, question: str, plan: QueryPlan, expenses: list[Expense]
) -> dict[str, Any]:
    stats = aggregate(expenses) if plan.is_filtered else None
    shown = expenses[:MAX_CONTEXT_RECEIPTS]
    context = [
        {
            "ref": n,
            "merchant": e.merchant,
            "date": e.transaction_date,
            "total": e.total,
            "currency": e.currency,
            "category": e.category,
            "subcategory": e.subcategory,
            "items": [i.description for i in e.items[:10]],
            "summary": e.summary,
            "needs_review": e.needs_review,
            "issues": e.issues[:5],
        }
        for n, e in enumerate(shown, start=1)
    ]
    user = {
        "question": question,
        "filters_applied": {k: v for k, v in vars(plan).items() if v},
        "statistics": stats,
        "receipts": context,
        "receipts_not_shown": max(0, len(expenses) - len(shown)),
    }
    response = client.chat.completions.create(
        model=deployment,
        messages=[
            {"role": "system", "content": ANSWER_PROMPT},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False, default=str)},
        ],
    )
    return {
        "answer": (response.choices[0].message.content or "").strip(),
        "plan": vars(plan),
        "statistics": stats,
        "sources": [
            {
                "ref": n,
                "id": e.id,
                "merchant": e.merchant,
                "date": e.transaction_date,
                "total": e.total,
                "currency": e.currency,
            }
            for n, e in enumerate(shown, start=1)
        ],
    }
