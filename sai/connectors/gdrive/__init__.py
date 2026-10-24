"""Google Drive Source Connector (LIVING-002B, ADR-071) — read-only, picked files only.

    Google Picker -> file id -> DriveAdapter -> SourceEnvelope -> K-003A pipeline -> STAGING

OAuth scope drive.file: Sai sees only what the person picks. No write-back,
no folder crawl, no sync, and no Knowledge growth before the person activates.
"""

from __future__ import annotations

from sai.connectors.gdrive.adapter import SUPPORTED_TYPES, DriveAdapter, FetchedFile, parse_file_id
from sai.connectors.gdrive.client import DriveClient
from sai.connectors.gdrive.oauth import SCOPE, DriveError, DriveOAuth

__all__ = ["SCOPE", "SUPPORTED_TYPES", "DriveAdapter", "DriveClient", "DriveError", "DriveOAuth", "FetchedFile", "parse_file_id"]
