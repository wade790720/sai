#!/usr/bin/env python3
"""CLI: stage a local .txt/.md/.html/.pdf source into a Knowledge ingestion run (K-003A).

No AI extraction. Always stages first — never writes destination Workspace/Pack.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sai.backup import require_runtime_stopped
from sai.knowledge.ingestion import IngestionError, IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind


def _parse_destination(raw: str) -> KnowledgeScope:
    text = raw.strip()
    if text.startswith("workspace."):
        return KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=text)
    if text.startswith("pack."):
        return KnowledgeScope(kind=KnowledgeScopeKind.KNOWLEDGE_PACK, id=text)
    if ":" in text:
        kind, _, sid = text.partition(":")
        kind = kind.strip().lower()
        if kind == "workspace":
            return KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=sid.strip())
        if kind in {"knowledge_pack", "pack"}:
            return KnowledgeScope(kind=KnowledgeScopeKind.KNOWLEDGE_PACK, id=sid.strip())
    raise SystemExit(
        "Invalid --destination. Use workspace.local-default or pack.<id> "
        "(or workspace:<id> / knowledge_pack:<id>)."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="K-003A Knowledge source intake → staging")
    parser.add_argument("--source", required=True, help="Path to .txt, .md, .html or .pdf source")
    parser.add_argument(
        "--destination",
        default="workspace.local-default",
        help="Requested final destination scope id (default: workspace.local-default)",
    )
    parser.add_argument("--title", default=None)
    parser.add_argument("--author", action="append", default=[], dest="authors")
    parser.add_argument("--run-id", default=None)
    parser.add_argument(
        "--staging-root",
        default=None,
        help="Override staging root (default: data/knowledge/staging)",
    )
    parser.add_argument("--port", type=int, default=8787,
                        help="port of the Sai that owns this data; writing stops while it listens")
    args = parser.parse_args(argv)
    require_runtime_stopped(args.port)

    request = IngestionRequest(
        source_path=str(Path(args.source)),
        requested_destination_scope=_parse_destination(args.destination),
        run_id=args.run_id,
        title=args.title,
        authors=list(args.authors),
    )

    try:
        run = run_ingestion(
            request,
            staging_root=Path(args.staging_root) if args.staging_root else None,
        )
    except (IngestionError, ValueError) as exc:
        code = getattr(exc, "code", None)
        print(f"FAILED: {exc}" + (f" ({code})" if code else ""), file=sys.stderr)
        return 1

    print(f"status: {run.status.value}")
    print(f"run_id: {run.run_id}")
    print(f"staging_scope: {run.staging_scope.kind.value}:{run.staging_scope.id}")
    print(
        "requested_destination: "
        f"{run.requested_destination_scope.kind.value}:{run.requested_destination_scope.id}"
    )
    print(f"segment_count: {run.segment_count}")
    print(f"content_hash: {run.content_hash}")
    print(f"manifest: {run.manifest_path}")
    print(f"staged_bundle: {run.staged_bundle_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
