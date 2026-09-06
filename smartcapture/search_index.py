"""Azure AI Search index for expenses: schema, upserts and hybrid (keyword + vector) queries."""

from __future__ import annotations

from typing import Any

from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery

VECTOR_PROFILE = "expense-vector-profile"
HNSW_CONFIG = "expense-hnsw"
VECTOR_FIELD = "content_vector"

RESULT_FIELDS = [
    "id",
    "merchant",
    "merchant_address",
    "transaction_date",
    "total",
    "subtotal",
    "tax",
    "tip",
    "currency",
    "category",
    "subcategory",
    "summary",
    "items_json",
    "issues",
    "needs_review",
    "confidence",
    "receipt_url",
    "created_at",
]


def build_index(name: str, dimensions: int) -> SearchIndex:
    T = SearchFieldDataType
    fields = [
        SimpleField(name="id", type=T.String, key=True, filterable=True),
        SearchableField(name="merchant", type=T.String, filterable=True, sortable=True, facetable=True),
        SearchableField(name="merchant_address", type=T.String),
        SimpleField(name="transaction_date", type=T.DateTimeOffset, filterable=True, sortable=True, facetable=True),
        SimpleField(name="total", type=T.Double, filterable=True, sortable=True),
        SimpleField(name="subtotal", type=T.Double),
        SimpleField(name="tax", type=T.Double),
        SimpleField(name="tip", type=T.Double),
        SimpleField(name="currency", type=T.String, filterable=True, facetable=True),
        SearchableField(name="category", type=T.String, filterable=True, facetable=True),
        SearchableField(name="subcategory", type=T.String, filterable=True, facetable=True),
        SearchableField(name="summary", type=T.String),
        SearchableField(name="items_text", type=T.String),
        SimpleField(name="items_json", type=T.String),
        SearchableField(name="issues", type=T.Collection(T.String)),
        SimpleField(name="needs_review", type=T.Boolean, filterable=True, facetable=True),
        SimpleField(name="confidence", type=T.Double),
        SearchableField(name="content", type=T.String),
        SimpleField(name="receipt_url", type=T.String),
        SimpleField(name="created_at", type=T.DateTimeOffset, filterable=True, sortable=True),
        SearchField(
            name=VECTOR_FIELD,
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=dimensions,
            vector_search_profile_name=VECTOR_PROFILE,
        ),
    ]
    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name=HNSW_CONFIG)],
        profiles=[VectorSearchProfile(name=VECTOR_PROFILE, algorithm_configuration_name=HNSW_CONFIG)],
    )
    return SearchIndex(name=name, fields=fields, vector_search=vector_search)


def ensure_index(index_client: Any, name: str, dimensions: int) -> None:
    """Create the index if it does not exist (idempotent)."""
    existing = set(index_client.list_index_names())
    if name not in existing:
        index_client.create_index(build_index(name, dimensions))


def upsert(search_client: Any, document: dict[str, Any]) -> None:
    results = search_client.merge_or_upload_documents(documents=[document])
    failed = [r for r in results if not r.succeeded]
    if failed:
        raise RuntimeError(f"Indexing failed: {failed[0].error_message}")


def hybrid_search(
    search_client: Any,
    text: str | None,
    vector: list[float] | None,
    filter: str | None = None,
    top: int = 10,
    order_by: list[str] | None = None,
) -> list[dict[str, Any]]:
    vector_queries = (
        [VectorizedQuery(vector=vector, k_nearest_neighbors=max(top, 10), fields=VECTOR_FIELD)] if vector else None
    )
    results = search_client.search(
        search_text=text or "*",
        vector_queries=vector_queries,
        filter=filter,
        top=top,
        order_by=order_by,
        select=RESULT_FIELDS,
    )
    return [dict(r) for r in results]


def get_document(search_client: Any, doc_id: str) -> dict[str, Any] | None:
    from azure.core.exceptions import ResourceNotFoundError

    try:
        return dict(search_client.get_document(key=doc_id, selected_fields=RESULT_FIELDS + ["content"]))
    except ResourceNotFoundError:
        return None
