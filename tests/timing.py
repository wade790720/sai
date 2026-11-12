"""Load-tolerant timing for complexity guards.

A fixed wall-clock cap fails when the machine is busy and passes a real quadratic when loosened. These guards
compare growth instead: the same code on a small and a large input, best of `repeat` runs each, interleaved so a
load spike hits both sizes alike.
"""
from __future__ import annotations

import math
import sys
import time
from typing import Any, Callable

# CPU time of this process: other processes on a busy machine do not count.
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

# 8x the input: linear code costs ~8x, quadratic ~64x. 24 sits between, ~3x from each.
LINEAR_8X = 24.0


def best_of(fn: Callable[[Any], Any], *inputs: Any, repeat: int = 3, min_run: float = 0.05) -> list[float]:
    """The fastest of `repeat` runs of fn on each input, in seconds per call; runs alternate between the inputs.

    A timed run calls fn enough times that the first input takes about `min_run` seconds: a run of a few
    milliseconds is mostly scheduler noise on a busy machine.
    """
    t0 = clock()
    fn(inputs[0])
    calls = max(1, math.ceil(min_run / max(clock() - t0, 1e-4)))
    best = [float("inf")] * len(inputs)
    for _ in range(repeat):
        for k, arg in enumerate(inputs):
            t0 = clock()
            for _ in range(calls):
                fn(arg)
            best[k] = min(best[k], (clock() - t0) / calls)
    return best


def growth(fn: Callable[[Any], Any], small: Any, large: Any, *, repeat: int = 3,
           floor: float = 1e-6) -> tuple[float, float, float]:
    """(ratio, small seconds, large seconds) per call. `floor` only keeps a zero reading from dividing."""
    t_small, t_large = best_of(fn, small, large, repeat=repeat)
    return t_large / max(t_small, floor), t_small, t_large
