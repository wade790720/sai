"""Find and archive test and demo data in Personal World stores (TEST-DATA-CLEANUP-001).

Scope: Knowledge Candidates, Domain Candidates, Domain Signals, Domain Placements and
Personal Context items. Never chats, highlights, daily plans/reviews, outcomes, memory
(CASE/PATTERN), skills or attachments.

    python scripts/cleanup_test_data.py --preview [--root PATH] [--before YYYY-MM-DD] [--json-out FILE]
    python scripts/cleanup_test_data.py --apply --from-preview FILE --groups g1,g3 --confirm CLEANUP [--root PATH]
    python scripts/cleanup_test_data.py --apply --from-preview FILE --groups g13 --members id1,id2 --confirm CLEANUP
    python scripts/cleanup_test_data.py --restore SNAPSHOT_ID [--root PATH]

--preview is strictly read-only: it opens the store files for reading only and constructs
no store (every store constructor creates its folder). --json-out may not point inside
the data root.

--apply recomputes the groups, refuses when they differ from the preview, takes a
PersonalWorldResetService snapshot, then appends one archive row per item through each
store's own retire path. No row is deleted or rewritten. --members archives only the named
ids; each must belong to one of the --groups in the preview. Stop the runtime first: a running
runtime keeps rows in memory and a later write of its own can override the archive row.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sai.jsonl_store import read_jsonl_safe  # noqa: E402
from sai.paths import _canonical, _inside, get_sai_root, real_data_dirs  # noqa: E402

CONFIRM = "CLEANUP"
ACTOR = "cleanup_test_data"
TICKET = "TEST-DATA-CLEANUP-001"
SANDBOX_WORKSPACE = "workspace.sandbox"  # sai.sandbox.WORKSPACE_ID, not imported: keeps preview imports small

#: store key -> file under <root>/data
FILES = {
    "knowledge_candidates": "cognition/candidates.jsonl",
    "domain_candidates": "world/domain_candidates.jsonl",
    "domain_signals": "world/domain_signals.jsonl",
    "domain_placements": "world/domain_placements.jsonl",
    "personal_context": "context/items.jsonl",
}

DEMO_TEXT = ("【示範】", "（示範）", "[Demo]")
# shortcut: a fixed word list, so "contest" or "testimony" never match; extend when the real preview misses wording
TEST_WORDS = re.compile(r"\b(test|tests|testing|smoke|dummy|fixture|lorem ipsum|e2e)\b|測試|示範|樣本資料", re.I)
_CONVERSATION_RUN = re.compile(r"^run_[0-9a-f]{12}$")

REASONS = {
    "adr069_demo": "ADR-069 sandbox demo data (sandbox workspace, SANDBOX_DEMO_SEED, demo flag or sandbox-seed actor)",
    "demo_or_test_wording": "text contains 【示範】 or test wording",
    "ingest_batch": "one ingestion run (ingest-<id>): its knowledge candidates and the placements that name that run",
    "before_cutoff": "created before the --before date (before the Owner's real use)",
    "source_run": "same store, source and creation day",
}
_PRIORITY = list(REASONS)
#: Only demo groups are proposed for selection; every other group waits for the Owner's choice.
DEFAULT_SELECTED = {"adr069_demo"}
NOTE_WORDING = "含測試字樣，可能是誤判；請先看樣本"
NOTE_DOMAIN = "套用後此領域不會再自動形成，需手動建立"
RUNTIME_PORT = 8787


# -- reading (read-only) ----------------------------------------------------


def _d(value: Any) -> dict[str, Any]:
    """Old or odd rows hold other shapes (a provenance string, say): treat them as empty."""
    return value if isinstance(value, dict) else {}


def _latest_rows(path: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(earliest row, latest row) per id, in first-seen order. read_jsonl_safe only reads."""
    rows, _ = read_jsonl_safe(path)
    first: dict[str, dict[str, Any]] = {}
    last: dict[str, dict[str, Any]] = {}
    for row in rows:
        rid = row.get("id")
        if not rid:
            continue
        first.setdefault(rid, row)
        last[rid] = row
    return [(first[rid], last[rid]) for rid in first]


def _retired(store: str, row: dict[str, Any]) -> bool:
    if store == "personal_context":
        return row.get("status", "active") != "active"
    if store == "knowledge_candidates":
        return row.get("status") == "REJECTED"
    if store == "domain_signals":
        return (_d(_d(row.get("metadata")).get("cleanup"))).get("status") == "archived"
    return row.get("lifecycle") == "REJECTED"


def _title(store: str, row: dict[str, Any]) -> str:
    if store == "domain_signals":
        text = row.get("label")
    elif store == "domain_candidates":
        text = row.get("display_name") or row.get("label")
    elif store == "domain_placements":
        text = f"{row.get('knowledge_ref')} -> {row.get('domain_ref')}"
    else:
        text = row.get("title")
    text = " ".join(str(text or "").split())
    return text if len(text) <= 60 else text[:59] + "…"


def _source(store: str, row: dict[str, Any]) -> str:
    """A short source name: where the item came from."""
    if store == "knowledge_candidates":
        origin = str(_d(row.get("provenance")).get("origin") or "unknown")
        run = str(row.get("run_id") or "")
        # a conversation run is one turn; an ingestion run names a whole source batch
        return origin if not run or _CONVERSATION_RUN.match(run) else f"{origin}:{run}"
    if store == "personal_context":
        return str(row.get("provenance") or "unknown")
    if store == "domain_signals":
        return str(row.get("origin") or "unknown")
    mix = _d(row.get("origin_mix"))
    return ",".join(sorted(mix)) or "unknown"


def _text(store: str, row: dict[str, Any]) -> str:
    payload = _d(row.get("payload"))
    parts = [row.get(k) for k in ("title", "label", "display_name", "content", "reason", "formation_reason",
                                  "description")]
    parts += [payload.get(k) for k in ("canonical_name", "description", "summary", "statement")]
    return " ".join(str(p) for p in parts if p)


def _is_demo(store: str, row: dict[str, Any], demo_ids: set[str]) -> bool:
    meta = _d(row.get("metadata"))
    refs = [str(r) for r in (row.get("observation_refs") or [])]
    return bool(
        SANDBOX_WORKSPACE in (row.get("workspace_id"), _d(row.get("owner")).get("workspace_id"))
        or meta.get("demo") is True
        or _d(row.get("provenance")).get("origin") == "SANDBOX_DEMO_SEED"
        or meta.get("confirmed_by") == "sandbox-seed"
        or any(r.startswith(("sandbox-seed:", "manual:sandbox-seed:")) for r in refs)
        or (store == "domain_placements" and {row.get("knowledge_ref"), row.get("domain_ref")} & demo_ids)
    )


def _ingest_run(store: str, row: dict[str, Any]) -> Optional[str]:
    """The ingestion run an item came from, when the row names exactly one. Signals and
    domain candidates from source growth carry no run id (only a provider key that several
    ingests of one source share), so they are never linked to a batch."""
    if store == "knowledge_candidates":
        run = str(row.get("run_id") or _d(row.get("provenance")).get("run_id") or "")
        return run if run.startswith("ingest-") else None
    if store == "domain_placements":
        runs = {str(r) for r in (row.get("observation_refs") or []) if str(r).startswith("ingest-")}
        return runs.pop() if len(runs) == 1 else None
    return None


def _row_hash(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def build_preview(root: Path, before: Optional[str]) -> dict[str, Any]:
    data = root / "data"
    items: list[dict[str, Any]] = []
    for store, rel in FILES.items():
        for first, last in _latest_rows(data / rel):
            if _retired(store, last):
                continue
            items.append({"store": store, "id": last["id"], "title": _title(store, last),
                          "created_at": str(first.get("created_at") or last.get("created_at") or ""),
                          "source": _source(store, last), "row": last})

    demo_ids: set[str] = set()
    for it in items:  # placements inherit demo from their endpoints, so mark the others first
        if it["store"] != "domain_placements" and _is_demo(it["store"], it["row"], set()):
            demo_ids.add(it["id"])

    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for it in items:
        store, row = it["store"], it["row"]
        if it["id"] in demo_ids or _is_demo(store, row, demo_ids):
            key = ("adr069_demo", store, "")
        elif any(t in _text(store, row) for t in DEMO_TEXT) or TEST_WORDS.search(_text(store, row)):
            key = ("demo_or_test_wording", store, "")
        elif _ingest_run(store, row):
            key = ("ingest_batch", "", _ingest_run(store, row))
        elif before and it["created_at"] and it["created_at"][:10] < before:
            key = ("before_cutoff", store, f"< {before}")
        else:
            key = ("source_run", store, f"{it['source']} @ {it['created_at'][:10] or 'unknown date'}")
        groups.setdefault(key, []).append(it)

    out_groups = []
    for n, key in enumerate(sorted(groups, key=lambda k: (_PRIORITY.index(k[0]), k[1], k[2])), start=1):
        members = sorted(groups[key], key=lambda it: (it["created_at"], it["store"], it["id"]))
        stores = sorted({it["store"] for it in members})
        notes = [NOTE_WORDING] if key[0] == "demo_or_test_wording" else []
        if "domain_candidates" in stores:
            notes.append(NOTE_DOMAIN)
        out_groups.append({
            "group_id": f"g{n}", "reason_code": key[0], "reason": REASONS[key[0]], "store": "+".join(stores),
            "key": key[2], "count": len(members), "default_selected": key[0] in DEFAULT_SELECTED, "notes": notes,
            "samples": [{k: it[k] for k in ("store", "id", "title", "created_at", "source")} for it in members[:3]],
            "members": [{"store": it["store"], "id": it["id"], "row_sha256": _row_hash(it["row"])} for it in members],
        })

    earliest: dict[str, dict[str, Any]] = {}
    for it in items:
        k = f"{it['store']} / {it['source']}"
        e = earliest.setdefault(k, {"earliest_created_at": it["created_at"], "count": 0})
        e["count"] += 1
        if it["created_at"] and (not e["earliest_created_at"] or it["created_at"] < e["earliest_created_at"]):
            e["earliest_created_at"] = it["created_at"]

    fingerprint = hashlib.sha256(json.dumps(
        [{k: g[k] for k in ("group_id", "reason_code", "store", "key", "members")} for g in out_groups],
        sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "ticket": TICKET, "mode": "preview", "root": str(root), "before": before,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "grouping_fingerprint": fingerprint, "groups": out_groups,
        # without --before nothing is guessed: the Owner reads these dates and picks the cutoff
        "earliest_by_source": dict(sorted(earliest.items())) if not before else {},
    }


def render_table(preview: dict[str, Any]) -> str:
    lines = [f"root: {preview['root']}   before: {preview['before'] or '(not set)'}",
             f"fingerprint: {preview['grouping_fingerprint']}", ""]
    for g in preview["groups"]:
        mark = "[x]" if g["default_selected"] else "[ ]"
        lines.append(f"{mark} {g['group_id']:>4}  {g['count']:>5}  {g['store']:<21} {g['reason_code']:<21} {g['key']}")
        lines += [f"{'':>12}注意：{note}" for note in g["notes"]]
        for s in g["samples"]:
            lines.append(f"{'':>12}{s['id']:<22} {s['created_at'][:19]:<19}  {s['source'][:28]:<28} {s['title']}")
    if not preview["groups"]:
        lines.append("(no active items)")
    if preview["earliest_by_source"]:
        lines += ["", "earliest created_at per source (pass --before YYYY-MM-DD to group by a cutoff):"]
        for k, v in preview["earliest_by_source"].items():
            lines.append(f"  {v['earliest_created_at'][:19]:<19}  {v['count']:>5}  {k}")
    return "\n".join(lines)


# -- guards -----------------------------------------------------------------


class Refused(SystemExit):
    def __init__(self, message: str) -> None:
        super().__init__(f"REFUSED: {message}")


def _is_real_root(root: Path) -> bool:
    data = _canonical(root / "data")
    return any(_inside(data, real) or _inside(real, data) for real in real_data_dirs())


def _runtime_listening(port: int = RUNTIME_PORT) -> bool:
    """Reads the OS listening table (netstat); never opens a connection to the port.
    Raises Refused when the table cannot be read, so an unknown state never passes."""
    import subprocess

    try:
        out = subprocess.run(["netstat", "-ano" if os.name == "nt" else "-an"], capture_output=True,
                             timeout=30, check=True).stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        raise Refused(f"cannot read the listening table to check port {port}: {exc}")
    return listening_in(out, port)


def listening_in(netstat_text: str, port: int) -> bool:
    for line in netstat_text.splitlines():
        toks = line.split()
        if not toks or not toks[0].lower().startswith("tcp"):
            continue
        addrs = [t for t in toks[1:] if ":" in t or t.count(".") == 4]
        if len(addrs) < 2:
            continue
        local, foreign = addrs[0], addrs[1]
        local_port = re.split(r"[:.]", local)[-1]
        # a localized state column is still covered: a listening socket has no remote end
        listening = "LISTEN" in line.upper() or foreign.endswith((":0", ":*", ".*"))
        if local_port == str(port) and listening:
            return True
    return False


def guard_runtime_stopped() -> None:
    if _runtime_listening():
        raise Refused(f"the Sai runtime is listening on 127.0.0.1:{RUNTIME_PORT}. Stop the runtime first "
                      "(it keeps rows in memory and would override or ignore this change), then run again")


def guard_write_root(root: Path, allow_real_root: bool) -> None:
    """--apply / --restore only. SAI_REQUIRE_ISOLATED_ROOT=1 refuses the real root even
    with --allow-real-root; otherwise the real root needs that flag."""
    if not _is_real_root(root):
        return
    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") == "1":
        raise Refused("SAI_REQUIRE_ISOLATED_ROOT=1 and the root is the person's real Sai data")
    if not allow_real_root:
        raise Refused("the root is the person's real Sai data; pass --allow-real-root to write there")


# -- apply / restore ----------------------------------------------------------


def _service(root: Path):
    from sai.runtime.about_you import AboutYouRepository
    from sai.runtime.domain_candidate import DomainCandidateStore
    from sai.runtime.domain_placement import DomainPlacementStore
    from sai.runtime.domain_signal import DomainSignalStore
    from sai.runtime.personal_context import PersonalContextStore
    from sai.runtime.world_reset import PersonalWorldResetService
    from sai.vocabulary import DEFAULT_WORKSPACE_ID

    data = root / "data"
    stores = {
        "personal_context": PersonalContextStore(persist_dir=data / "context"),
        "domain_signals": DomainSignalStore(persist_dir=data / "world"),
        "domain_candidates": DomainCandidateStore(persist_dir=data / "world"),
        "domain_placements": DomainPlacementStore(persist_dir=data / "world"),
    }
    service = PersonalWorldResetService(
        workspace_id=DEFAULT_WORKSPACE_ID, **stores, snapshot_dir=data / "world_snapshots",
        extra_files={"knowledge_candidates": data / FILES["knowledge_candidates"]},
        # The runtime's reset snapshots include the note; without it, --restore would refuse them.
        about_you=AboutYouRepository(persist_dir=data / "context"))
    return service, stores


def _archive(store_key: str, stores: dict[str, Any], knowledge: Any, item_id: str, note: str) -> str:
    """One archive row through the store's own retire path. Returns what happened."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    marker = {"status": "archived", "by": ACTOR, "ticket": TICKET, "note": note, "at": now}
    if store_key == "knowledge_candidates":
        from sai.cognition.candidates import reject_candidate

        cand = knowledge.get(item_id)
        if cand is None:
            return "missing"
        if cand.status == "CONFIRMED":
            return "skipped_confirmed"  # CONFIRMED is terminal (ALLOWED_TRANSITIONS); the Owner decides
        reject_candidate(knowledge, item_id, rejected_by=ACTOR, reason=f"{TICKET} {note}")
        return "archived"
    store = stores[store_key]
    if store.get(item_id) is None:
        return "missing"
    if store_key == "domain_candidates":
        store.reject(item_id, reason=f"{TICKET} {note}")
    elif store_key == "domain_placements":
        store.detach(item_id, by=ACTOR, reason=f"{TICKET} {note}")
    else:  # personal_context (status=archived, lifecycle kept) and signals (no lifecycle): the store's append path
        old = store.get(item_id)
        changes: dict[str, Any] = {"updated_at": now, "metadata": {**old.metadata, "cleanup": marker}}
        if store_key == "personal_context":
            changes["status"] = "archived"
        store._append_and_index(replace(old, **changes))
    return "archived"


def apply(root: Path, preview_path: Path, group_ids: list[str], confirm: str, allow_real_root: bool,
          member_ids: Optional[list[str]] = None) -> dict:
    if confirm != CONFIRM:
        raise Refused(f"typed confirmation required: --confirm {CONFIRM}")
    try:
        saved = json.loads(preview_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read --from-preview {preview_path}: {exc}")
    if _canonical(Path(saved.get("root", ""))) != _canonical(root):
        raise Refused(f"the preview was made for root {saved.get('root')}, not {root}")
    known = {g["group_id"] for g in saved.get("groups", [])}
    unknown = [g for g in group_ids if g not in known]
    if unknown or not group_ids:
        raise Refused(f"unknown group id(s): {unknown or '(none given)'}; known: {sorted(known)}")
    if member_ids is not None:
        if not member_ids:
            raise Refused("--members is empty; name at least one item id")
        dupes = sorted({m for m in member_ids if member_ids.count(m) > 1})
        if dupes:
            raise Refused(f"duplicate --members id(s): {dupes}")
        allowed = {m["id"] for g in saved["groups"] if g["group_id"] in group_ids for m in g["members"]}
        outside = [m for m in member_ids if m not in allowed]
        if outside:
            raise Refused(f"--members id(s) not in groups {group_ids} of that preview: {outside}")
    guard_write_root(root, allow_real_root)
    guard_runtime_stopped()

    current = build_preview(root, saved.get("before"))
    if current["grouping_fingerprint"] != saved.get("grouping_fingerprint"):
        raise Refused("the data changed since that preview; run --preview again")

    from sai.cognition.candidates import KnowledgeCandidateStore

    service, stores = _service(root)
    manifest = service.snapshot(actor=ACTOR, action="pre_cleanup")  # before any write, or nothing is written
    knowledge = KnowledgeCandidateStore(persist_dir=root / "data" / "cognition")
    results: dict[str, dict[str, int]] = {}
    archived_ids: list[str] = []
    by_id = {g["group_id"]: g for g in current["groups"]}
    for gid in group_ids:
        g = by_id[gid]
        counts = results.setdefault(gid, {})
        for m in g["members"]:
            if member_ids is not None and m["id"] not in member_ids:
                continue
            what = _archive(m["store"], stores, knowledge, m["id"], f"{gid} {g['reason_code']}")
            counts[what] = counts.get(what, 0) + 1
            if what == "archived":
                archived_ids.append(m["id"])
    restore = f'python scripts/cleanup_test_data.py --restore {manifest.snapshot_id} --root "{root}"'
    if allow_real_root and _is_real_root(root):
        restore += " --allow-real-root"
    return {"ticket": TICKET, "mode": "apply", "root": str(root), "snapshot_id": manifest.snapshot_id,
            "groups": results, "archived_ids": archived_ids, "restore_command": restore}


def restore(root: Path, snapshot_id: str, allow_real_root: bool) -> dict:
    guard_write_root(root, allow_real_root)
    guard_runtime_stopped()
    service, _ = _service(root)
    result = service.restore(snapshot_id=snapshot_id, actor=ACTOR)
    return {"ticket": TICKET, "mode": "restore", "root": str(root), **result.to_dict()}


# -- CLI ----------------------------------------------------------------------


def _date(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--restore", metavar="SNAPSHOT_ID")
    ap.add_argument("--root", help="SAI root (holds data/); default: the normal SAI_ROOT resolution")
    ap.add_argument("--before", type=_date, help="YYYY-MM-DD: group items created before this date")
    ap.add_argument("--json-out", type=Path, help="preview: write the JSON here (outside the data root)")
    ap.add_argument("--from-preview", type=Path, help="apply: the preview JSON the groups come from")
    ap.add_argument("--groups", default="", help="apply: comma-separated group ids, e.g. g1,g3")
    ap.add_argument("--members", help="apply: comma-separated item ids inside --groups; archive only these")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--allow-real-root", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a cp950 console must not crash on a title
    root = Path(args.root).expanduser().resolve() if args.root else get_sai_root()

    if args.preview:
        if args.json_out and _inside(_canonical(args.json_out.parent), _canonical(root / "data")):
            raise Refused("--json-out must not be inside the data root (preview is read-only)")
        preview = build_preview(root, args.before)
        print(render_table(preview))
        if args.json_out:
            args.json_out.write_text(json.dumps(preview, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"\npreview JSON: {args.json_out}")
        return 0
    if args.apply:
        if not args.from_preview:
            raise Refused("--apply needs --from-preview PATH (the JSON a --preview wrote)")
        groups = [g.strip() for g in args.groups.split(",") if g.strip()]
        members = None if args.members is None else [m.strip() for m in args.members.split(",") if m.strip()]
        if members is not None and not groups:
            raise Refused("--members needs --groups (the groups those ids belong to)")
        out = apply(root, args.from_preview, groups, args.confirm, args.allow_real_root, members)
    else:
        out = restore(root, args.restore, args.allow_real_root)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.apply:
        print(f"\nsnapshot: {out['snapshot_id']}\nrestore with: {out['restore_command']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
