"""Windows active window perception."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class ActiveWindowInfo:
    title: str = ""
    hwnd: int = 0
    process_id: int = 0
    process_name: str = ""
    error: Optional[str] = None


def get_active_window() -> ActiveWindowInfo:
    """Read foreground window title + process on Windows; graceful fallback elsewhere."""
    try:
        import sys

        if sys.platform != "win32":
            return ActiveWindowInfo(error="not_windows")

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ActiveWindowInfo(error="no_foreground_window")

        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        process_name = ""
        try:
            import win32api
            import win32con
            import win32process

            handle = win32api.OpenProcess(
                win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                False,
                pid.value,
            )
            try:
                process_name = win32process.GetModuleFileNameEx(handle, 0)
                process_name = process_name.split("\\")[-1]
            finally:
                win32api.CloseHandle(handle)
        except Exception:
            # Fallback via psutil-less ctypes QueryFullProcessImageName if needed
            process_name = _process_name_fallback(pid.value)

        return ActiveWindowInfo(
            title=title,
            hwnd=int(hwnd),
            process_id=int(pid.value),
            process_name=process_name,
        )
    except Exception as exc:  # noqa: BLE001
        return ActiveWindowInfo(error=str(exc))


def _process_name_fallback(pid: int) -> str:
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value.split("\\")[-1]
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""
    return ""
