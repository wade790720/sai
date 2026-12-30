"""The requests of one organise run of the standing queue (ADR-134 point 8)."""

from __future__ import annotations

from typing import Any

from sai.knowledge.auto_growth_guard import Stopped, _Guard
from sai.knowledge.auto_growth_queue import DONE, PENDING, UNCERTAIN
from sai.knowledge.library_reorg import PURPOSE as REORG
from sai.knowledge.library_reorg import parse
from sai.knowledge.requests_in_use import RowsInUse, TakenAway
from sai.models.provider_chain import walk_json


def organise(auto: Any, guard: _Guard, models: list[str]) -> tuple[str, str | None]:
    """Asks about every source the grant may send now, batch by batch. Returns the state of the item and why."""
    reorg = auto.core.library_reorg
    rows = auto._organize_rows(guard.grant)
    by_id = {row["id"]: row for row in rows}
    guard.planned = list(by_id)

    def build(asked: list[dict[str, Any]]) -> Any:
        if not guard.answered:  # after an unusable answer the batch still names each source that was sent
            guard.batch = [row["id"] for row in asked]
        return reorg.build_request(asked, reorg.run_titles(list(by_id)))

    provider = guard.grant["provider"]
    for planned in reorg.batches(list(by_id)):
        taken = auto.jobs.job_sources()
        ids = [sid for sid in planned if sid not in taken]
        if not ids:
            continue
        batch = [by_id[sid] for sid in ids]
        guard.answered = False
        asking = RowsInUse(guard, auto.library, batch, build)
        try:
            response, _attempts, _stop, parsed = walk_json(
                asking,
                reorg.build_request(batch),
                provider=provider,
                models=models,
                task_type=REORG,
                parse_fn=parse,
            )
        except Stopped:
            return PENDING, guard.stopped
        except TakenAway:
            continue
        except Exception:
            if guard.lost:
                return UNCERTAIN, guard.lost
            raise
        if guard.lost:
            return UNCERTAIN, guard.lost
        if not guard.answered:
            return PENDING, guard.stopped or guard.refused or "no_answer"
        if parsed is not None:
            written = reorg._write(
                parsed,
                asking.rows,
                model=getattr(response, "model", None) or "",
                provider=provider,
                scope=f"standing:{guard.grant['id']}",
            )
            got = {p["source_id"] for p in written["proposals"]}
            reorg.mark_asked([row["id"] for row in asking.rows if row["id"] not in got], answered=True)
    return DONE, None
