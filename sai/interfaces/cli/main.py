"""CLI entrypoints for Sai v0.1."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from sai.backup import require_runtime_stopped
from sai.paths import ensure_data_dirs, get_sai_root

console = Console()
_port_option = click.option("--port", default=8787, show_default=True, type=int,
                            help="Port of the Sai that owns this data; the command stops while it listens")


def _print_json(data: Any) -> None:
    console.print_json(json.dumps(data, ensure_ascii=False, default=str))


@click.group()
@click.version_option(version="0.1.0", prog_name="sai")
def cli() -> None:
    """Sai, Personal Cognitive OS (v0.1)"""
    from sai.paths import assert_isolated_root

    assert_isolated_root()  # TEST-ISOLATION-002: before ensure_data_dirs creates anything
    ensure_data_dirs()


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


@cli.command("record-outcome")
@click.argument("episode_id")
@click.argument("outcome", type=click.Choice(["positive", "neutral", "negative"]))
@click.option("--note", default="", help="Optional evaluation note")
@_port_option
def record_outcome(episode_id: str, outcome: str, note: str, port: int) -> None:
    """Manually record outcome for a decision episode."""
    require_runtime_stopped(port)
    from sai.core.event_bus import EventType, default_bus

    db = get_sai_root() / "data" / "memory" / "sai_memory.db"
    try:
        conn = sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)
        try:
            with conn:
                sql = "UPDATE episodes SET outcome = ?, evaluation = ? WHERE id = ?"
                ok = conn.execute(sql, (outcome, note, episode_id)).rowcount > 0
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc) and "unable to open" not in str(exc):
            raise
        ok = False  # no episode database or table to update
    if ok:
        default_bus.publish(EventType.OUTCOME_RECORDED, {"id": episode_id, "outcome": outcome})
        console.print(f"[green]Recorded outcome={outcome} for {episode_id}[/green]")
    else:
        console.print(f"[red]Episode not found: {episode_id}[/red]")
        sys.exit(1)


@cli.group("notion")
def notion() -> None:
    """Notion Source Connector (LIVING-002A), read-only, manual import."""


@notion.command("status")
def notion_status() -> None:
    """Check the Notion integration token and what it can see."""
    from sai.connectors.notion import NotionClient, NotionError

    client = NotionClient()
    if not client.configured():
        console.print("[yellow]NOTION_TOKEN is not set.[/yellow]")
        console.print(
            "Create an internal integration at https://www.notion.so/my-integrations, "
            "then put the token in .env.local as NOTION_TOKEN=..."
        )
        sys.exit(1)
    try:
        me = client.whoami()
    except NotionError as exc:
        console.print(f"[red]{exc}[/red]")
        if exc.hint:
            console.print(f"[dim]{exc.hint}[/dim]")
        sys.exit(1)
    bot = me.get("bot") or {}
    console.print(
        Panel.fit(
            f"[bold]Integration:[/bold] {me.get('name') or me.get('id')}\n"
            f"[bold]Workspace:[/bold] {bot.get('workspace_name') or bot.get('workspace_id') or 'unknown'}\n"
            f"[bold]API version:[/bold] {client.api_version}\n"
            "[dim]Only pages explicitly shared with this integration are readable.[/dim]",
            title="Notion connector",
        )
    )


@notion.command("import")
@click.argument("page")
@click.option(
    "--include-child-pages",
    is_flag=True,
    help="Also import pages nested inside this one (off by default).",
)
@click.option("--max-pages", default=None, type=int, help="Cap on pages in one tree import")
@click.option("--max-child-depth", default=None, type=int, help="How deep to follow child pages")
@click.option("--json", "as_json", is_flag=True, help="Print the machine-readable summary")
@_port_option
def notion_import(
    page: str,
    include_child_pages: bool,
    max_pages: Optional[int],
    max_child_depth: Optional[int],
    as_json: bool,
    port: int,
) -> None:
    """Import a Notion page into Knowledge STAGING.

    PAGE is a Notion page URL or a page id. By default ONLY that page is read;
    pages nested inside it stay as references. Pass --include-child-pages to
    import the descendants too, each as its own Source.

    Nothing is activated either way: run `/v1/knowledge/<run_id>/activate` or
    use the Knowledge UI afterwards if you want it live.
    """
    require_runtime_stopped(port)
    from sai.connectors.notion import NotionAdapter, NotionError, NotionInputError

    kwargs = {}
    if max_pages is not None:
        kwargs["max_pages"] = max_pages
    if max_child_depth is not None:
        kwargs["max_child_depth"] = max_child_depth

    try:
        report = NotionAdapter(**kwargs).import_tree(
            page, include_child_pages=include_child_pages
        )
    except NotionInputError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)
    except NotionError as exc:
        console.print(f"[red]{exc}[/red]")
        if exc.hint:
            console.print(f"[dim]{exc.hint}[/dim]")
        sys.exit(1)

    summary = report.summary()
    if as_json:
        _print_json(summary)
        sys.exit(0 if report.ok else 1)

    for result in report.results:
        page_summary = result.summary()
        state = "unchanged" if result.unchanged else page_summary["status"]
        depth = result.envelope.metadata.get("notion_depth") or 0
        console.print(
            f"{'  ' * int(depth)}[bold]{page_summary['title']}[/bold] "
            f"[dim]{page_summary['notion_page_id']} · {state} · "
            f"{page_summary['segments'] or 0} segments[/dim]"
        )

    console.print(
        Panel.fit(
            f"imported   {summary['imported']}\n"
            f"unchanged  {summary['unchanged']}\n"
            f"failed     {summary['failed']}\n"
            f"skipped    {summary['skipped']}\n"
            f"text       {report.results[0].content_path.parent if report.results else '-'}",
            title="Staged — NOT activated",
        )
    )

    for failure in report.failures:
        console.print(f"[red]failed {failure['page_id']}: {failure['error']}[/red]")
        if failure.get("hint"):
            console.print(f"[dim]{failure['hint']}[/dim]")
    for limit in summary["limit_reached"]:
        console.print(f"[yellow]{limit}[/yellow]")
    for result in report.results:
        for warning in result.summary()["warnings"]:
            console.print(f"[yellow]{result.fetched.page_id}: {warning}[/yellow]")
        unsupported = result.summary()["unsupported_blocks"]
        if unsupported:
            console.print(
                f"[dim]{result.fetched.page_id} kept as markers: {', '.join(unsupported)}[/dim]"
            )

    if not include_child_pages and report.results and report.results[0].fetched.child_page_ids:
        console.print(
            f"[dim]{len(report.results[0].fetched.child_page_ids)} child page(s) referenced but "
            "not imported — pass --include-child-pages to bring them in.[/dim]"
        )

    if not report.ok:
        sys.exit(1)


@cli.group("youtube")
def youtube() -> None:
    """YouTube Source Connector (LIVING-002C), transcripts into STAGING."""


@youtube.command("import")
@click.argument("video")
@click.option(
    "--transcript",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Transcript file (.txt, .md, .vtt or .srt). Required — see below.",
)
@click.option("--collection", default=None, help="Attach this video to a SourceCollection id")
@click.option(
    "--claimed-origin",
    default=None,
    help=(
        "Where YOU say the transcript came from, e.g. youtube_transcript_panel. "
        "Recorded as your claim — it never makes the transcript platform-verified."
    ),
)
@click.option(
    "--auto-transcript",
    is_flag=True,
    help=(
        "Have Gemini transcribe the video (needs GEMINI_API_KEY, public videos "
        "only). The result is MODEL_DERIVED and carries no usable timestamps."
    ),
)
@click.option("--offline", is_flag=True, help="Skip the metadata lookup entirely")
@click.option("--json", "as_json", is_flag=True, help="Print the machine-readable summary")
@_port_option
def youtube_import(
    video: str,
    transcript: Optional[Path],
    collection: Optional[str],
    claimed_origin: Optional[str],
    auto_transcript: bool,
    offline: bool,
    as_json: bool,
    port: int,
) -> None:
    """Import a YouTube video's transcript into Knowledge STAGING.

    VIDEO is a YouTube URL (watch, youtu.be, shorts, live) or a video id.

    A TRANSCRIPT FILE IS REQUIRED. YouTube's official API only allows caption
    download for videos the caller owns, so Sai cannot fetch one for you. Use
    the transcript panel on YouTube, or any tool you already trust, and pass
    the file. Nothing is activated.
    """
    require_runtime_stopped(port)
    from sai.connectors.youtube import (
        GeminiTranscriptProvider,
        TranscriptError,
        TranscriptRequired,
        YouTubeAdapter,
        YouTubeClient,
        YouTubeInputError,
    )

    provider = None
    if auto_transcript:
        if transcript is not None:
            console.print(
                "[red]--auto-transcript and --transcript are mutually exclusive[/red]"
            )
            console.print("[dim]drop one: a Source has exactly one transcript[/dim]")
            sys.exit(1)
        provider = GeminiTranscriptProvider()

    adapter = YouTubeAdapter(YouTubeClient(offline=offline))
    try:
        result = adapter.import_video(
            video,
            transcript=transcript,
            provider=provider,
            collection_id=collection,
            claimed_origin=claimed_origin,
        )
    except TranscriptRequired as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        console.print(f"[dim]{exc.hint}[/dim]")
        sys.exit(1)
    except (YouTubeInputError, TranscriptError) as exc:
        console.print(f"[red]{exc}[/red]")
        hint = getattr(exc, "hint", "")
        if hint:
            console.print(f"[dim]{hint}[/dim]")
        sys.exit(1)

    summary = result.summary()
    if as_json:
        _print_json(summary)
        return

    completeness = summary["transcript_completeness"]
    model = summary.get("transcript_generated_by")
    authority = summary["transcript_authority"]
    console.print(
        Panel.fit(
            f"[bold]{summary['title']}[/bold]\n"
            f"video       {summary['video_id']}  ({summary['metadata_source']})\n"
            f"channel     {summary['channel'] or '-'}\n"
            f"transcript  {summary['transcript_method']} · {authority} · {completeness}\n"
            f"run         {summary['run_id']} ({summary['status']})\n"
            f"segments    {summary['segments'] or 0}  cues {summary['cues']}\n"
            f"text        {summary['text']}",
            title="Staged — NOT activated",
        )
    )
    if summary["unchanged_since_last_import"]:
        console.print(f"[dim]Transcript is identical to run {summary['previous_run_id']}.[/dim]")
    if summary["duplicates_collapsed"]:
        console.print(
            f"[dim]{summary['duplicates_collapsed']} rolling-caption duplicate line(s) collapsed.[/dim]"
        )
    for warning in summary["warnings"]:
        console.print(f"[yellow]{warning}[/yellow]")


@cli.group("notebooklm")
def notebooklm() -> None:
    """NotebookLM bridge (LIVING-002C), import a curated collection."""


@notebooklm.command("import")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--title", default=None, help="Name for the collection")
@click.option(
    "--note",
    "notes",
    multiple=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Mark a file as NotebookLM-GENERATED synthesis, not an original source. Repeatable.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the machine-readable summary")
@_port_option
def notebooklm_import(
    path: Path, title: Optional[str], notes: tuple, as_json: bool, port: int
) -> None:
    """Import an exported NotebookLM notebook as a SourceCollection.

    PATH is a folder of exported sources, or one manifest file listing them.
    Consumer NotebookLM has no public API, so Sai reads what you export. It
    does not log in, scrape, or automate a browser.

    Use --note for anything NotebookLM WROTE (a summary, a study guide). Those
    are kept distinguishable from the sources they were written about, so a
    summary can never be quoted as if it were the interview.
    """
    require_runtime_stopped(port)
    from sai.connectors.notebooklm import NotebookLMBridge, NotebookLMError

    try:
        report = NotebookLMBridge().import_notebook(
            path, title=title, notes=list(notes)
        )
    except NotebookLMError as exc:
        console.print(f"[red]{exc}[/red]")
        if exc.hint:
            console.print(f"[dim]{exc.hint}[/dim]")
        sys.exit(1)

    summary = report.summary()
    if as_json:
        _print_json(summary)
        sys.exit(0 if report.ok else 1)

    for member in report.collection.members:
        mark = "note" if member.origin.value == "SYNTHESIS" else "source"
        console.print(
            f"  [{member.state.value.lower()}] {member.title} [dim]({mark})[/dim]"
        )

    console.print(
        Panel.fit(
            f"collection  {summary['collection_id']}\n"
            f"title       {summary['title']}\n"
            f"members     {summary['members']}  "
            f"(original {summary['original']}, synthesis {summary['synthesis']})\n"
            f"imported    {summary['imported']}  unchanged {summary['unchanged']}\n"
            f"pending     {summary['pending']}  unresolved {summary['unresolved']}\n"
            f"failed      {summary['failed']}",
            title="Staged — NOT activated",
        )
    )
    for failure in report.failures:
        console.print(f"[red]failed {failure['ref']}: {failure['error']}[/red]")
    pending = [m for m in report.collection.members if m.state.value == "PENDING"]
    if pending:
        console.print(
            f"[dim]{len(pending)} YouTube source(s) listed but not imported — "
            "each needs its own transcript via `sai youtube import`.[/dim]"
        )
    if not report.ok:
        sys.exit(1)


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
