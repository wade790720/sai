"""Examples for process_killed_by_name.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file."""

import shutil
from collections.abc import Callable
from typing import Any


def stop_by_name(run: Callable[..., Any]) -> None:
    # ruleid: process-killed-by-name
    run(["taskkill", "/F", "/IM", "python.exe"], check=False)
    # ruleid: process-killed-by-name
    run(["pkill", "-f", "vite"], check=False)
    # ruleid: process-killed-by-name
    run("taskkill /F /IM python.exe", shell=False)
    # ruleid: process-killed-by-name
    run(["powershell", "-Command", "Stop-Process -Name python -Force"], check=False)


def stop_the_child(run: Callable[..., Any], pid: int) -> None:
    # ok: process-killed-by-name
    run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False)
    # ok: process-killed-by-name
    run(["pkill", "-P", str(pid)], check=False)


def tell_without_stopping(log: Callable[[str], None]) -> str | None:
    # ok: process-killed-by-name
    log("Never run taskkill /IM python.exe; stop the PID you started.")
    # ok: process-killed-by-name
    return shutil.which("pkill")
