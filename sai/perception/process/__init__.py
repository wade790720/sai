from __future__ import annotations

import logging
from typing import List


def list_running_processes(limit: int = 200) -> List[str]:
    try:
        import sys

        if sys.platform != "win32":
            return []
        return _toolhelp_processes(limit)
    except Exception as exc:
        logging.getLogger(__name__).warning("process list not read (%s)", type(exc).__name__)
        return []


def _toolhelp_processes(limit: int = 200) -> List[str]:
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == -1:
        return []
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    result: list[str] = []
    seen: set[str] = set()
    try:
        more = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while more and len(result) < limit:
            name = entry.szExeFile
            if name and name not in seen:
                seen.add(name)
                result.append(name)
            more = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return sorted(result, key=str.lower)
