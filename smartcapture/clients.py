"""Factories for Azure SDK clients.

Each service accepts an API key, or falls back to Microsoft Entra ID (managed identity in Azure,
`az login` locally) through DefaultAzureCredential when no key is configured.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from azure.core.credentials import AzureKeyCredential

from .config import Settings

COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


@lru_cache(maxsize=1)
def _default_credential() -> Any:
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def _credential(key: str) -> Any:
    return AzureKeyCredential(key) if key else _default_credential()


def document_intelligence(settings: Settings) -> Any:
    from azure.ai.documentintelligence import DocumentIntelligenceClient

    settings.require("docintel_endpoint")
    return DocumentIntelligenceClient(settings.docintel_endpoint, _credential(settings.docintel_key))


def openai(settings: Settings) -> Any:
    from openai import AzureOpenAI

    settings.require("openai_endpoint")
    if settings.openai_key:
        return AzureOpenAI(
            azure_endpoint=settings.openai_endpoint,
            api_key=settings.openai_key,
            api_version=settings.openai_api_version,
        )
    from azure.identity import get_bearer_token_provider

    return AzureOpenAI(
        azure_endpoint=settings.openai_endpoint,
        azure_ad_token_provider=get_bearer_token_provider(_default_credential(), COGNITIVE_SCOPE),
        api_version=settings.openai_api_version,
    )


def search(settings: Settings) -> Any:
    from azure.search.documents import SearchClient

    settings.require("search_endpoint")
    return SearchClient(settings.search_endpoint, settings.search_index, _credential(settings.search_key))


def search_index(settings: Settings) -> Any:
    from azure.search.documents.indexes import SearchIndexClient

    settings.require("search_endpoint")
    return SearchIndexClient(settings.search_endpoint, _credential(settings.search_key))


def receipts_container(settings: Settings) -> Any | None:
    """Blob container for original receipt images, or None when storage is not configured."""
    from azure.storage.blob import BlobServiceClient

    if settings.receipts_connection:
        service = BlobServiceClient.from_connection_string(settings.receipts_connection)
    elif settings.receipts_account_url:
        service = BlobServiceClient(settings.receipts_account_url, credential=_default_credential())
    else:
        return None
    return service.get_container_client(settings.receipts_container)
