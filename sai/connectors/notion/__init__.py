"""Notion Source Connector (LIVING-002A) — read-only, manual import.

    Notion page -> NotionAdapter -> SourceEnvelope -> K-003A pipeline -> STAGING

API version 2026-03-11. No write-back, no webhooks, no sync, no workspace
crawl, and no automatic Knowledge growth — importing a page stages a Source
and nothing else.
"""

from __future__ import annotations

from sai.connectors.notion.adapter import (
    FetchedPage,
    ImportReport,
    ImportResult,
    NotionAdapter,
    NotionInputError,
    parse_page_ref,
)
from sai.connectors.notion.client import (
    NOTION_TOKEN_ENV,
    NOTION_VERSION,
    EnvNotionCredentials,
    NotionClient,
    NotionCredentials,
    NotionError,
    NotionForbidden,
    NotionNotFound,
    NotionRateLimited,
    NotionTokenMissing,
    NotionTransportError,
    NotionUnauthorized,
    NotionWriteForbidden,
    StaticNotionCredentials,
)

__all__ = [
    "EnvNotionCredentials",
    "FetchedPage",
    "ImportReport",
    "ImportResult",
    "NOTION_TOKEN_ENV",
    "NOTION_VERSION",
    "NotionAdapter",
    "NotionClient",
    "NotionCredentials",
    "NotionError",
    "NotionForbidden",
    "NotionInputError",
    "NotionNotFound",
    "NotionRateLimited",
    "NotionTokenMissing",
    "NotionTransportError",
    "NotionUnauthorized",
    "NotionWriteForbidden",
    "StaticNotionCredentials",
    "parse_page_ref",
]
