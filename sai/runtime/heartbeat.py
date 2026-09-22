"""Cognitive-loop heartbeat (3D board: "is the background loop alive?").

`sai run --loop` is a separate OS process, so the runtime server cannot ask it
anything and cannot see it in its own memory. The loop writes a small file each
tick; the server reads the file and judges its age.

Deliberately NOT done: checking whether the pid is alive. On Windows
`os.kill(pid, 0)` is not a probe - it terminates the process. Age of the last
tick is the only signal used, and it is enough: a loop that ticks every 2s and
has been silent for 10s is not doing its job whether or not the pid exists.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.paths import get_data_dir

# A tick is `poll_interval_seconds` apart. Three missed ticks is stale, with a
# floor so a fast interval does not flap on one slow perception call.
STALE_AFTER_TICKS = 3
STALE_FLOOR_S = 10.0


def heartbeat_path() -> Path:
    return get_data_dir() / "runtime" / "loop.json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def write_loop_heartbeat(
    *,
    state: str,
    ticks: int,
    interval_s: float,
    started_at: str,
    active_universe: Optional[str] = None,
) -> None:
    """Best-effort. The loop must never stop because it could not say so."""
    try:
        path = heartbeat_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "state": state,  # running | stopped
                    "pid": os.getpid(),
                    "ticks": ticks,
                    "interval_s": interval_s,
                    "started_at": started_at,
                    "last_tick_at": _now().isoformat(timespec="seconds"),
                    # Universe name only - never the active app or window
                    # title, which can carry private content.
                    "active_universe": active_universe,
                }
            ),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError:
        pass


def read_loop_status(now: Optional[datetime] = None) -> dict[str, Any]:
    """NOT_SEEN | RUNNING | STALE | STOPPED, plus what the loop last reported."""
    path = heartbeat_path()
    if not path.is_file():
        return {"state": "NOT_SEEN"}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(str(raw["last_tick_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "NOT_SEEN"}

    now = now or _now()
    age = max(0.0, (now - last).total_seconds())
    interval = float(raw.get("interval_s") or 2.0)
    if raw.get("state") == "stopped":
        state = "STOPPED"
    elif age > max(STALE_FLOOR_S, STALE_AFTER_TICKS * interval):
        state = "STALE"
    else:
        state = "RUNNING"
    return {
        "state": state,
        "pid": raw.get("pid"),
        "ticks": raw.get("ticks"),
        "interval_s": interval,
        "started_at": raw.get("started_at"),
        "last_tick_at": raw.get("last_tick_at"),
        "age_s": round(age, 1),
        "active_universe": raw.get("active_universe"),
    }
