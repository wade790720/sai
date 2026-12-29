from __future__ import annotations

import math
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32")
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.QueryProcessCycleTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ulonglong)]
    _cycles = ctypes.c_ulonglong()
    _process = _kernel32.GetCurrentProcess()

    def clock() -> float:
        """CPU cycles of this process / 3e9, about seconds. Windows' process_time moves in ~16 ms steps."""
        _kernel32.QueryProcessCycleTime(_process, ctypes.byref(_cycles))
        return _cycles.value / 3e9
else:
    clock = time.process_time


def research_time_ends_in(monkeypatch: pytest.MonkeyPatch, stage: str, reached: threading.Event) -> None:
    """Research time stands still until the first call of `stage` sets `reached`, and is over from then on.

    With a real limit of a fraction of a second, a busy machine is past it before that call starts."""
    from sai.runtime import research

    def now() -> float:
        calling = any(t.name == f"research-{stage}" for t in threading.enumerate())
        over = reached.is_set() or (calling and reached.wait(10))
        return 2.0 * research.BUDGET["max_seconds"] if over else 0.0

    monkeypatch.setattr(research, "_monotonic", now)


LINEAR_8X = 24.0


def growth(
    fn: Callable[[Any], Any],
    small: Any,
    large: Any,
    *,
    bound: float = LINEAR_8X,
    repeat: int = 3,
    max_repeat: int = 9,
    min_run: float = 0.05,
    floor: float = 1e-6,
) -> tuple[float, float, float]:
    """(ratio, small seconds, large seconds) per call: the fastest run of fn on each input, runs alternating.

    At least `repeat` rounds, then more, up to `max_repeat`, while the ratio is at or over `bound`. Load only adds
    time, so each extra round brings both minimums closer to the unloaded cost, and the ratio closer to the true
    one: a linear scan drops back under the bound, a quadratic clearly over it stays over (one near the bound can
    pass on a later round).
    A timed run calls fn enough times that the small input takes about `min_run` seconds: a run of a few
    milliseconds is mostly scheduler noise. `floor` only keeps a zero reading from dividing.
    """
    t0 = clock()
    fn(small)
    calls = max(1, math.ceil(min_run / max(clock() - t0, 1e-4)))
    best = [float("inf"), float("inf")]
    for done in range(1, max_repeat + 1):
        for k, arg in enumerate((small, large)):
            t0 = clock()
            for _ in range(calls):
                fn(arg)
            best[k] = min(best[k], (clock() - t0) / calls)
        ratio = best[1] / max(best[0], floor)
        if done >= repeat and ratio < bound:
            break
    return ratio, best[0], best[1]
