"""Screen capture abstractions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sai.paths import get_sai_root


@dataclass
class CaptureResult:
    ok: bool
    path: Optional[str] = None
    width: int = 0
    height: int = 0
    error: Optional[str] = None


def capture_screen(filename: str = "screen_full.png") -> CaptureResult:
    """Capture full screen to data/cache. Optional for v0.1 loops."""
    try:
        from PIL import ImageGrab

        img = ImageGrab.grab()
        out_dir = get_sai_root() / "data" / "cache"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / filename
        img.save(path)
        return CaptureResult(ok=True, path=str(path), width=img.width, height=img.height)
    except Exception as exc:  # noqa: BLE001
        return CaptureResult(ok=False, error=str(exc))


def capture_active_window(filename: str = "screen_active.png") -> CaptureResult:
    """Capture active window region when possible; else fall back to full screen."""
    try:
        import sys

        if sys.platform != "win32":
            return capture_screen(filename)

        import ctypes
        from ctypes import wintypes

        from PIL import ImageGrab

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return capture_screen(filename)

        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        bbox = (rect.left, rect.top, rect.right, rect.bottom)
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return capture_screen(filename)

        img = ImageGrab.grab(bbox=bbox)
        out_dir = get_sai_root() / "data" / "cache"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / filename
        img.save(path)
        return CaptureResult(ok=True, path=str(path), width=img.width, height=img.height)
    except Exception as exc:  # noqa: BLE001
        # Fallback
        result = capture_screen(filename)
        if not result.ok:
            result.error = str(exc)
        return result
