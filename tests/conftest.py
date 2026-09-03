"""Test doubles for the Azure clients. No network or Azure subscription is needed to run the tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FakeOpenAI:
    """Mimics AzureOpenAI: chat.completions.create and embeddings.create."""

    def __init__(self, chat_replies: list[Any] | None = None, dims: int = 8):
        self.chat_replies = list(chat_replies or [])
        self.chat_calls: list[dict[str, Any]] = []
        self.embedding_calls: list[str] = []
        self.dims = dims
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat))
        self.embeddings = SimpleNamespace(create=self._embed)

    def _chat(self, **kwargs: Any) -> Any:
        self.chat_calls.append(kwargs)
        reply = self.chat_replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    def _embed(self, model: str, input: str) -> Any:
        self.embedding_calls.append(input)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1] * self.dims)])


class FakeSearch:
    """Mimics SearchClient with an in-memory document store."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.queries: list[dict[str, Any]] = []

    def merge_or_upload_documents(self, documents: list[dict[str, Any]]) -> list[Any]:
        for d in documents:
            self.docs[d["id"]] = {**self.docs.get(d["id"], {}), **d}
        return [SimpleNamespace(succeeded=True, error_message=None) for _ in documents]

    def search(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.queries.append(kwargs)
        return list(self.docs.values())[: kwargs.get("top") or 50]

    def get_document(self, key: str, selected_fields: list[str] | None = None) -> dict[str, Any]:
        from azure.core.exceptions import ResourceNotFoundError

        if key not in self.docs:
            raise ResourceNotFoundError("not found")
        return self.docs[key]


@pytest.fixture
def fake_search() -> FakeSearch:
    return FakeSearch()
