"""Load-tolerant timing for complexity guards.

A fixed wall-clock cap fails when the machine is busy and passes a real quadratic when loosened. These guards
compare growth instead: the same code on a small and a large input, best of `repeat` runs each, interleaved so a
load spike hits both sizes alike.
"""
from __future__ import annotations

import sys
import time
from typing import Any, Callable

# CPU time of this process: other processes on a busy machine do not count. Windows updates it in ~16 ms steps,
# too coarse for these runs, so there the wall clock is used.
clock = time.perf_counter if sys.platform == "win32" else time.process_time

# 8x the input: linear code costs ~8x, quadratic ~64x. 24 sits between, ~3x from each.
LINEAR_8X = 24.0


def best_of(fn: Callable[[Any], Any], *inputs: Any, repeat: int = 3) -> list[float]:
    """The fastest of `repeat` runs of fn on each input, in seconds; runs alternate between the inputs."""
    best = [float("inf")] * len(inputs)
    for _ in range(repeat):
        for k, arg in enumerate(inputs):
            t0 = clock()
            fn(arg)
            best[k] = min(best[k], clock() - t0)
    return best


def growth(fn: Callable[[Any], Any], small: Any, large: Any, *, repeat: int = 3,
           floor: float = 1e-3) -> tuple[float, float, float]:
    """(ratio, small seconds, large seconds). Runs under `floor` seconds are noise, not growth."""
    t_small, t_large = best_of(fn, small, large, repeat=repeat)
    return t_large / max(t_small, floor), t_small, t_large
