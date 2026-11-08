"""Read-only check of one workspace's claim store (ADR-112 §8). With --backfill, proposes the claims a saved
topic essence should have produced, through the normal propose path.

A new claim's propose op_id includes its random claim id, so the op id alone does not make a rerun safe. A rerun
writes nothing because the proposal first matches the claim already written and then adds no new row (a no-op).
Run --backfill only with the runtime stopped: the store lock is per process, so a live runtime writing the same
file at the same time is not serialized against this script.

    python scripts/claims_check.py [--root <SAI_ROOT>] [--workspace <id>] [--backfill]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sai.jsonl_store import read_jsonl_safe  # noqa: E402
from sai.knowledge.claims import ClaimStore  # noqa: E402
from sai.knowledge.library import Library  # noqa: E402
from sai.knowledge.topics import TopicRegistry  # noqa: E402
from sai.knowledge.workspace_store import default_workspace_root  # noqa: E402
from sai.paths import get_sai_root  # noqa: E402
from sai.vocabulary import DEFAULT_WORKSPACE_ID  # noqa: E402


def uncarried_renames(library: Library, registry: TopicRegistry) -> list[dict[str, str]]:
    """Accepted rename_domain proposals whose target shelf has another id than the source shelf, or none."""
    rows, _stats = read_jsonl_safe(library.file.parent / "proposals.jsonl")
    latest = {row["id"]: row for row in rows if isinstance(row, dict) and row.get("id")}
    out = []
    for prop in latest.values():
        frm, to = prop.get("from") or {}, prop.get("to") or {}
        if prop.get("status") != "ACCEPTED" or not prop.get("rename_domain") or frm.get("domain") != prop["rename_domain"]:
            continue
        if not to.get("topic") or frm.get("topic") != to.get("topic"):
            continue
        before = registry.resolve(str(frm["domain"]), str(frm["topic"]), create=False)
        after = registry.resolve(str(to["domain"]), str(to["topic"]), create=False)
        if before is None or before != after:
            out.append({"proposal": prop["id"], "from": f"{frm['domain']} / {frm['topic']}", "to": f"{to['domain']} / {to['topic']}",
                        "from_id": before or "", "to_id": after or ""})
    return out


def backfill(library: Library) -> int:
    """Propose claims for every saved topic essence (no question), through the normal write path."""
    from sai.runtime.essence import write_claims

    rows, _stats = read_jsonl_safe(library.file.parent / "essence.jsonl")
    made = 0
    for row in rows:
        key = str(row.get("key") or "")
        if not key.startswith("topic:") or row.get("question") or not isinstance(row.get("result"), dict):
            continue
        made += write_claims(library, row["result"])
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", help="SAI_ROOT (default: the configured one)")
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE_ID)
    parser.add_argument("--knowledge-root", help="the workspace knowledge folder (default: data/knowledge/workspace)")
    parser.add_argument("--backfill", action="store_true", help="propose claims for saved topic essences")
    args = parser.parse_args(argv)
    root = Path(args.root) if args.root else get_sai_root()
    knowledge_root = Path(args.knowledge_root) if args.knowledge_root else (
        default_workspace_root() if not args.root else root / "data" / "knowledge" / "workspace")
    library = Library(args.workspace, root=knowledge_root)
    store = ClaimStore.for_library(library)
    report = {"workspace": args.workspace, "file": str(store.file), **store.verify(),
              "uncarried_renames": uncarried_renames(library, store.topics)}
    if args.backfill:
        report["backfilled"] = backfill(library)
        report.update({k: v for k, v in store.verify().items() if k != "ok"})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] and not report["uncarried_renames"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
