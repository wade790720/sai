"""The 整理 button's path for tests: a grant from the consent, one job, run to its end (no thread, no network).

Returns the shape tests read: ok, error (a refused grant's code, or the first failed batch's reason),
the PENDING suggestions this job wrote, the counts of its batches, and the job itself.
"""

from __future__ import annotations

from typing import Any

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
    rows = [p for p in reorg._current().values() if p.get("job_id") == job["id"] and p.get("status") == "PENDING"]
    return {"ok": job["state"] == SUCCEEDED, "error": failed[0] if failed else job["reason"], "proposals": rows,
            "counts": (job.get("result") or {}).get("counts") or {}, "job": job}
