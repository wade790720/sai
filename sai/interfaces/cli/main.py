"""CLI entrypoints for Sai v0.1."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

import click
from rich.console import Console
from rich.panel import Panel

from sai.backup import require_runtime_stopped
from sai.paths import ensure_data_dirs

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


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
