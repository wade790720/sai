"""Write today's rows of every "your data" store to tests/fixtures/data_compat/.

    python scripts/data_compat_fixtures.py

Runs the 1m volume of scripts/ui_fixtures.py in a new temp SAI_ROOT, then a short usage
flow on the live runtime's core (mock model, no key, no network) for the stores that volume
leaves empty, then the same flow as a second Workspace. Every row comes from the stores' own
write path. Never rerun it to make a failing tests/test_data_compat.py pass: those rows are
what a person already has on disk.
"""

from __future__ import annotations

import base64
import io
import os
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "tests" / "fixtures" / "data_compat"
#: Rows kept per file, so the fixtures stay small enough to read in a review.
MAX_ROWS = 40
SECOND_WORKSPACE = "workspace.fixture-second"
SKILL_MD = ("---\nname: weekly-review\ndescription: Use when planning the weekly review of projects.\n---\n\n"
            "# Weekly review\n\nList open projects, then pick three goals.\n")


def _use(core) -> None:
    from sai.cognition.growth import GrowthEvent
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
    from sai.knowledge.source_alias import HUMAN_SUPPLIED
    from sai.runtime import self_document
    from sai.runtime.schema import SaiRequest
    from sai.runtime.self_review import generate_self_review

    runs = []
    thread_id = None
    for text in ("我想規劃每週回顧", "幫我列出這週的三個目標", "上次的回顧哪裡可以更好？"):
        resp, thread = core.chat(SaiRequest(input=text), thread_id=thread_id)
        thread_id = thread["id"]
        runs.append(resp.run_id)
    core.record_outcome(runs[0], outcome_type="SUCCESS", feedback="有幫助", user_confirmed=True)
    for run_id in runs[1:]:
        core.record_outcome(run_id, outcome_type="FAILURE", feedback="不是我要的")
    generate_self_review(run_ids=runs, workspace_id=core.workspace_id, events=core.events,
                         outcomes=core.outcomes, reviews=core.reviews, proposals=core.proposals)
    message = core.list_thread_messages(thread_id)[0]
    core.create_excerpt({"quote": message["content"][:6], "note": "回顧要固定時間", "intent": "INSIGHT",
                         "anchor": {"kind": "chat", "thread_id": thread_id, "message_id": message["id"],
                                    "start": 0, "end": 6}})
    self_document.owner_update_narrative(core, "GOAL", {"text": "今年想把每週回顧變成習慣。"})
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as zf:
        zf.writestr("SKILL.md", SKILL_MD)
    core.skill_import({"zip_base64": base64.b64encode(package.getvalue()).decode()})
    core.world.domain_signals.record(workspace_id=core.workspace_id, label="個人效率", reason="每週回顧")
    core.growth.candidates.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=core.growth.ref, title="每週回顧", payload={"canonical_name": "每週回顧"},
        provenance={"origin": "USER_STATEMENT", "source_refs": []}))
    # list() without owner returns every Workspace's candidates.
    candidate_ids = [c.id for c in core.growth.candidates.list(owner=core.growth.ref)[:2]]
    core.growth.growth.append(GrowthEvent(owner=core.growth.ref, summary="fixture growth", candidate_ids=candidate_ids))
    source_id = next((row["source_id"] for row in core.library._rows()), None)
    if source_id:  # the 1m volume fills only the default Workspace's Library
        core.source_aliases.add(workspace_id=core.workspace_id, source_id=source_id, alias="回顧筆記",
                                actor="owner", supplied_by=HUMAN_SUPPLIED)
    code = core.capture.new_code(core.workspace_id)["code"]
    core.capture.complete(core.workspace_id, code, "chrome-extension://" + "a" * 32)


def _second(core) -> None:
    """The rows the 1m volume writes only for the default Workspace, written for this one."""
    from sai.changes import SOURCE_IMPORTED, record_change
    from sai.runtime import letter
    from sai.runtime.domain_candidate import DomainObservation, SupportKind
    from sai.runtime.domain_placement import PlacementObservation

    ws = core.workspace_id
    core.personal_context.create(category="GOAL", title="每週回顧", content="每週日晚上回顧。", workspace_id=ws)
    region = core.domain_candidates.form_or_reinforce(workspace_id=ws, label="個人效率", observation=DomainObservation(
        SupportKind.EXPLICIT_USER_NAMED, "fixture:個人效率", reason="fixture", explicit_user_named=True))
    concept = core.growth.candidates.list(owner=core.growth.ref)[0].id
    core.domain_placements.record_or_reinforce(workspace_id=ws, knowledge_ref=concept, domain_ref=region.id,
                                               observation=PlacementObservation(SupportKind.EXPLICIT_USER_NAMED,
                                                                                "fixture:second", reason="fixture",
                                                                                explicit=True))
    record_change(SOURCE_IMPORTED, subject_kind="source", subject_id="src_second", summary="匯入回顧筆記",
                  refs=["src_second"], tenant_id=ws)
    # A second later, so the change above falls inside the letter's window (`through` drops the microseconds).
    letter.today_letter(tenant_id=ws, offset_minutes=0, writer=letter.router_writer(core.router),
                        context=letter.confirmed_context(core.personal_context, ws), tally=letter.store_tally(core),
                        now=datetime.now(timezone.utc) + timedelta(seconds=1))


def _copy(src: Path, dst: Path) -> int:
    if src.suffix == ".json":
        shutil.copyfile(src, dst)
        return 1
    lines = [line for line in src.read_bytes().splitlines(keepends=True) if line.strip()]
    if len(lines) > MAX_ROWS:  # the oldest and the newest rows: the volume's, then the usage flow's
        lines = lines[:MAX_ROWS // 2] + lines[-MAX_ROWS // 2:]
    dst.write_bytes(b"".join(lines))
    return len(lines)


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="sai-data-compat-"))
    import ui_fixtures

    ui_fixtures.generate("1m", root, as_of=datetime(2026, 11, 1, tzinfo=timezone.utc))  # sets SAI_ROOT to root
    from sai.runtime import data_compat
    from sai.runtime import server as srv

    core = srv._build_core(True)
    _use(core)
    # A second Workspace's rows, so a reader that renames workspace_id or tenant_id cannot
    # fall back to the default id and still load every row as it was.
    os.environ["SAI_WORKSPACE_ID"] = SECOND_WORKSPACE
    second = srv._build_core(True)
    _use(second)
    _second(second)
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for key, (files, _count) in data_compat.STORES.items():
        for name, path in files(core).items():
            if not path.is_file() or not path.stat().st_size:
                missing.append(f"{key}: {path}")
                continue
            print(f"{name}: {_copy(path, OUT / name)} rows")
    for line in missing:
        print(f"no rows written for {line}", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
