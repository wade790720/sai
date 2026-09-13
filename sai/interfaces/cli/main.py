"""CLI entrypoints for Sai v0.1."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from sai.paths import ensure_data_dirs, get_sai_root

console = Console()


def _print_json(data: Any) -> None:
    console.print_json(json.dumps(data, ensure_ascii=False, default=str))


@click.group()
@click.version_option(version="0.1.0", prog_name="sai")
def cli() -> None:
    """Sai — Personal Cognitive OS (v0.1)"""
    ensure_data_dirs()


@cli.command()
@click.option("--once/--loop", default=True, help="Run one tick (default) or continuous loop")
@click.option("--ticks", default=None, type=int, help="Max ticks when looping")
def run(once: bool, ticks: Optional[int]) -> None:
    """Start Sai cognitive loop."""
    from sai.core.orchestrator import DecisionOrchestrator

    orch = DecisionOrchestrator()
    result = orch.run(once=once, max_ticks=ticks)
    decision = result.get("decision", {})
    interrupt = result.get("interrupt", {})
    world = result.get("world_state", {})
    system = world.get("system", {})

    console.print(
        Panel.fit(
            f"[bold]Universe:[/bold] {world.get('active_universe')}\n"
            f"[bold]App:[/bold] {system.get('active_app')}\n"
            f"[bold]Window:[/bold] {system.get('active_window')}\n"
            f"[bold]Interrupt:[/bold] {interrupt.get('level')} (score={interrupt.get('score')})\n"
            f"[bold]Decision:[/bold] {decision.get('message')}\n"
            f"[bold]Episode:[/bold] {result.get('episode_id')}",
            title="Sai tick result",
        )
    )


@cli.command()
def status() -> None:
    """Show Sai status snapshot."""
    from sai.core.orchestrator import DecisionOrchestrator
    from sai.perception.sense import build_world_state
    from sai.core.universe_router import UniverseRouter

    orch = DecisionOrchestrator()
    # Refresh perception for status without full record spam? Still one light sense:
    ws = build_world_state(include_processes=False)
    UniverseRouter().apply(ws)
    orch.context.update(ws)
    st = orch.status()

    table = Table(title="Sai status")
    table.add_column("Field")
    table.add_column("Value")
    for key in (
        "sai_status",
        "version",
        "mode",
        "active_app",
        "active_window",
        "active_universe",
        "model_provider",
        "memory",
        "hermes",
    ):
        table.add_row(key, str(st.get(key)))
    console.print(table)


@cli.command("chat")
@click.option("--live-prefer", is_flag=True, help="Prefer cloud providers first")
@click.option("--once", default=None, help="Single message then exit")
def chat(live_prefer: bool, once: Optional[str]) -> None:
    """Sai Core conversation loop (RUNTIME-002)."""
    from sai.runtime.chat import main as chat_main

    argv: list[str] = []
    if live_prefer:
        argv.append("--live-prefer")
    if once is not None:
        argv.extend(["--once", once])
    raise SystemExit(chat_main(argv))


@cli.command()
def doctor() -> None:
    """Run environment diagnostics."""
    from sai.doctor import run_doctor

    report = run_doctor()
    table = Table(title="Sai doctor")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for item in report["checks"]:
        color = {"ok": "green", "warn": "yellow", "fail": "red"}.get(item["status"], "white")
        table.add_row(item["name"], f"[{color}]{item['status']}[/{color}]", item.get("detail", ""))
    console.print(table)
    console.print(f"Summary: {report['summary']}")


@cli.command()
def world() -> None:
    """Show current World State."""
    from sai.core.universe_router import UniverseRouter
    from sai.perception.sense import build_world_state

    ws = build_world_state()
    UniverseRouter().apply(ws)
    _print_json(ws.snapshot())


@cli.command()
@click.option("--limit", default=10, show_default=True)
def memory(limit: int) -> None:
    """Show recent episodic memory."""
    from sai.core.memory_manager import MemoryManager
    from sai.core.learning_engine import LearningEngine

    mm = MemoryManager()
    recent = mm.episodic.list_recent(limit)
    stats = LearningEngine(mm).summarize()
    console.print(Panel.fit(json.dumps(stats, ensure_ascii=False, indent=2), title="Learning stats"))
    _print_json(recent)


@cli.command()
def universes() -> None:
    """List Universes and status."""
    from sai.universes import discover_universes

    us = discover_universes()
    table = Table(title="Universes")
    table.add_column("Name")
    table.add_column("Agents")
    table.add_column("Tools")
    for name, u in us.items():
        table.add_row(name, str(len(u.get_agents())), str(len(u.get_tools())))
    console.print(table)


@cli.command("test-perception")
def test_perception() -> None:
    """Test active window / process perception."""
    from sai.perception.windows import get_active_window
    from sai.perception.process import list_running_processes
    from sai.perception.screen import capture_screen, capture_active_window

    win = get_active_window()
    procs = list_running_processes(limit=30)
    full = capture_screen("doctor_screen.png")
    active = capture_active_window("doctor_active.png")
    _print_json(
        {
            "active_window": win.__dict__,
            "process_sample": procs[:15],
            "process_count": len(procs),
            "capture_screen": full.__dict__,
            "capture_active_window": active.__dict__,
        }
    )


@cli.command("record-outcome")
@click.argument("episode_id")
@click.argument("outcome", type=click.Choice(["positive", "neutral", "negative"]))
@click.option("--note", default="", help="Optional evaluation note")
def record_outcome(episode_id: str, outcome: str, note: str) -> None:
    """Manually record outcome for a decision episode."""
    from sai.core.learning_engine import LearningEngine
    from sai.core.event_bus import default_bus, EventType

    ok = LearningEngine().record_outcome(episode_id, outcome, note)
    if ok:
        default_bus.publish(EventType.OUTCOME_RECORDED, {"id": episode_id, "outcome": outcome})
        console.print(f"[green]Recorded outcome={outcome} for {episode_id}[/green]")
    else:
        console.print(f"[red]Episode not found: {episode_id}[/red]")
        sys.exit(1)


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
