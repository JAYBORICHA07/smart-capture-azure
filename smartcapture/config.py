"""Settings loaded from environment variables (Function App settings / local.settings.json)."""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """A required setting is missing."""


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    # Azure AI Document Intelligence
    docintel_endpoint: str = ""
    docintel_key: str = ""
    # Azure OpenAI
    openai_endpoint: str = ""
    openai_key: str = ""
    openai_api_version: str = "2025-04-01-preview"
    chat_deployment: str = "gpt-5-mini"
    embedding_deployment: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    # Azure AI Search
    search_endpoint: str = ""
    search_key: str = ""
    search_index: str = "expenses"
    # Azure AI Speech
    speech_region: str = ""
    speech_key: str = ""
    # Blob storage for the original receipt images (optional)
    receipts_connection: str = ""
    receipts_account_url: str = ""
    receipts_container: str = "receipts"
    # Optional shared code that callers must send in the x-access-code header
    access_code: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            docintel_endpoint=_get("DOCUMENTINTELLIGENCE_ENDPOINT"),
            docintel_key=_get("DOCUMENTINTELLIGENCE_KEY"),
            openai_endpoint=_get("AZURE_OPENAI_ENDPOINT"),
            openai_key=_get("AZURE_OPENAI_KEY"),
            openai_api_version=_get("AZURE_OPENAI_API_VERSION", cls.openai_api_version),
            chat_deployment=_get("AZURE_OPENAI_CHAT_DEPLOYMENT", cls.chat_deployment),
            embedding_deployment=_get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", cls.embedding_deployment),
            embedding_dimensions=int(_get("AZURE_OPENAI_EMBEDDING_DIMENSIONS", str(cls.embedding_dimensions))),
            search_endpoint=_get("AZURE_SEARCH_ENDPOINT"),
            search_key=_get("AZURE_SEARCH_KEY"),
            search_index=_get("AZURE_SEARCH_INDEX", cls.search_index),
            speech_region=_get("AZURE_SPEECH_REGION"),
            speech_key=_get("AZURE_SPEECH_KEY"),
            receipts_connection=_get("RECEIPTS_STORAGE_CONNECTION"),
            receipts_account_url=_get("RECEIPTS_STORAGE_ACCOUNT_URL"),
            receipts_container=_get("RECEIPTS_CONTAINER", cls.receipts_container),
            access_code=_get("APP_ACCESS_CODE"),
        )

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise ConfigError(f"Missing settings: {', '.join(missing)}")
