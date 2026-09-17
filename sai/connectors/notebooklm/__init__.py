"""NotebookLM bridge (LIVING-002C) — the curation, not the conclusions.

Consumer NotebookLM has no public API. Nothing here reverse-engineers one:
the bridge reads material the person exports, builds a SourceCollection from
it, and keeps NotebookLM-generated synthesis distinguishable from the
original sources it was written about.
"""

from __future__ import annotations

from sai.connectors.notebooklm.bridge import (
    NotebookImportReport,
    NotebookLMBridge,
    NotebookLMError,
)

__all__ = ["NotebookImportReport", "NotebookLMBridge", "NotebookLMError"]
