"""Interactive Sai Core CLI (RUNTIME-002 verification tool).

  python scripts/sai_chat.py
  python -m sai.runtime.chat
  python -m sai chat
"""

from __future__ import annotations

import argparse
import sys

from rich.console import Console
from rich.panel import Panel

from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest

console = Console()


def _print_status(core: SaiCore) -> None:
    st = core.safe_status()
    lines = [
        f"Sai Core: {st.get('sai_core')}",
        f"State: {st.get('state')}",
        f"Development mode: {st.get('development_mode')}",
        f"Prefer mock: {st.get('prefer_mock')}",
        f"Conversation turns: {st.get('conversation_turns')}",
        "",
        "Providers:",
    ]
    for name, info in (st.get("providers") or {}).items():
        lines.append(
            f"  {name}: configured={info.get('configured')} "
            f"available={info.get('available')} enabled={info.get('enabled')}"
        )
    console.print(Panel("\n".join(lines), title="Sai Core /status"))


def run_repl(*, prefer_mock: bool = True, development_mode: bool = True) -> int:
    core = SaiCore(prefer_mock=prefer_mock, development_mode=development_mode)
    mode = "DEGRADED / DEV MODE" if prefer_mock or development_mode else "READY"
    console.print(Panel.fit(f"Sai Core ready.\n{mode}\nCommands: /status /clear /quit", title="Sai"))

    while True:
        try:
            raw = console.input("[bold]>[/bold] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye.")
            return 0
        if not raw:
            continue
        if raw in {"/quit", "/exit", "/q"}:
            console.print("Bye.")
            return 0
        if raw == "/status":
            _print_status(core)
            continue
        if raw == "/clear":
            core.clear_session()
            console.print("Session cleared.")
            continue

        resp = core.handle(SaiRequest(input=raw))
        meta_bits = []
        if resp.development_fallback:
            meta_bits.append("development_fallback=true")
        if resp.provider:
            meta_bits.append(f"provider={resp.provider}")
        if resp.model:
            meta_bits.append(f"model={resp.model}")
        if resp.degraded:
            meta_bits.append("degraded=true")
        if resp.capability:
            meta_bits.append(f"capability={resp.capability}")
        footer = " | ".join(meta_bits)
        console.print(
            Panel(
                resp.text or "(empty)",
                title="Sai",
                subtitle=footer or None,
            )
        )
        for w in resp.warnings:
            console.print(f"[yellow]warning:[/yellow] {w}")
        for e in resp.errors:
            console.print(f"[red]error:[/red] {e}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sai Core conversation CLI")
    parser.add_argument(
        "--live-prefer",
        action="store_true",
        help="Prefer cloud providers via ModelRouter (may degrade to mock)",
    )
    parser.add_argument(
        "--once",
        metavar="TEXT",
        help="Send a single message and exit (non-interactive)",
    )
    args = parser.parse_args(argv)
    prefer_mock = not args.live_prefer
    if args.once is not None:
        core = SaiCore(prefer_mock=prefer_mock, development_mode=True)
        resp = core.handle(SaiRequest(input=args.once))
        console.print(resp.text)
        if resp.development_fallback:
            console.print("[dim]development_fallback=true[/dim]")
        return 0 if resp.status != "error" else 1
    return run_repl(prefer_mock=prefer_mock, development_mode=True)


if __name__ == "__main__":
    raise SystemExit(main())
