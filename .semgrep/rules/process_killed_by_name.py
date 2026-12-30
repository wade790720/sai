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
    # ruleid: process-killed-by-name
    run(["taskkill", "-F", "-IM", "python.exe"], check=False)
    # ruleid: process-killed-by-name
    run(args=["taskkill", "/F", "/IM", "python.exe"], check=False)
    # ruleid: process-killed-by-name
    run(args="pkill -f vite", check=False)


async def stop_by_name_in_a_shell(os: Any, subprocess: Any, asyncio: Any) -> None:
    # ruleid: process-killed-by-name
    os.popen("taskkill /F /IM python.exe")
    # ruleid: process-killed-by-name
    subprocess.getoutput("taskkill /F /IM python.exe")
    # ruleid: process-killed-by-name
    subprocess.getstatusoutput("pkill -f vite")
    # ruleid: process-killed-by-name
    await asyncio.create_subprocess_shell("taskkill /F /IM python.exe")
    # ruleid: process-killed-by-name
    await asyncio.create_subprocess_shell(cmd="taskkill /F /IM python.exe")


def stop_the_child(run: Callable[..., Any], pid: int) -> None:
    # ok: process-killed-by-name
    run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False)
    # ok: process-killed-by-name
    run(["pkill", "-P", str(pid)], check=False)
    # ok: process-killed-by-name
    run(args=["taskkill", "/PID", str(pid), "/T", "/F"], check=False)
    # ok: process-killed-by-name
    run(args=["pkill", "-P", str(pid)], check=False)


async def stop_the_child_in_a_shell(os: Any, asyncio: Any) -> None:
    # ok: process-killed-by-name
    os.popen("taskkill /PID 4711 /T /F")
    # ok: process-killed-by-name
    await asyncio.create_subprocess_shell("pkill -P 4711")


def tell_without_stopping(log: Callable[[str], None]) -> str | None:
    # ok: process-killed-by-name
    log("Never run taskkill /IM python.exe; stop the PID you started.")
    # ok: process-killed-by-name
    return shutil.which("pkill")
