from __future__ import annotations

from typing import Any

from sai.jsonl_store import read_jsonl_safe
from sai.knowledge.library_jobs import SUCCEEDED, LibraryJobs
from sai.knowledge.library_reorg import ReorgError


def organise(reorg: Any, consent: Any) -> dict[str, Any]:
    jobs = LibraryJobs(reorg)
    try:
        grant = jobs.grant(consent=consent)
    except ReorgError as exc:
        if exc.code == "nothing_to_organize":
            return {"ok": True, "error": None, "proposals": [], "counts": {"catalogue": 0}, "job": None}
        return {"ok": False, "error": exc.code, "proposals": [], "counts": {}, "job": None}
    job = jobs.process(jobs.create(grant["id"])["id"])
    failed = [b["reason"] for b in job["batches"] if b["status"] != "done"]
    # Each suggestion as the run wrote it: an existing region is applied when the job ends (ADR-134 point 8).
    first: dict[str, Any] = {}
    for row in read_jsonl_safe(reorg.file)[0]:
        if row.get("job_id") == job["id"]:
            first.setdefault(row["id"], row)
    rows = list(first.values())
    return {"ok": job["state"] == SUCCEEDED, "error": failed[0] if failed else job["reason"], "proposals": rows,
            "counts": (job.get("result") or {}).get("counts") or {}, "job": job}
