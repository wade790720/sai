"""One handbook from a folder of files, and what the same model writes from the same files with one sentence.

  python scripts/handbook_compare.py FOLDER --out DIR [--subject TEXT] [--language en]

Uses the ChatGPT plan through the Codex CLI, in a temporary SAI_ROOT (a copy of config/, an empty data/). The real
data/ is not read or written. No server, no port. At most 1 + `calls` of the preview requests; it prints that number
first. 2 to 10 files.

Writes into DIR: handbook.md (the body), handbook.json (the stored version, with the marks and quotes of each passage), one-sentence.md
(the plain answer), check.json (model, calls, tokens, the quote check, the sources) and store/ (the job and step rows).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ONE_SENTENCE = {
    "zh-TW": "把這些來源整理成一份好讀的文件，{about}用台灣的繁體中文寫。",
    "en": "Turn these sources into one document that reads well, {about}written in English.",
}
ABOUT = {"zh-TW": "主題是{}，", "en": "on {}, "}


def spawn(argv: list[str]) -> int:
    root = Path(tempfile.mkdtemp(prefix="sai700-root-"))
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(SAI_ROOT=str(root), SAI_REQUIRE_ISOLATED_ROOT="1", SAI_CODEX_SUBSCRIPTION="1", PYTHONIOENCODING="utf-8")
    try:
        return subprocess.call(
            [sys.executable, "-u", str(Path(__file__).resolve()), *argv, "--in-root"], cwd=ROOT, env=env
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)


def read_folder(core: Any, folder: Path) -> list[str]:
    cid = core.collections.create(core.workspace_id, folder.name)["id"]
    for file in sorted(p for p in folder.iterdir() if p.is_file()):
        data = file.read_bytes()
        core.collections.add_file(cid, core.workspace_id, file.name, lambda sink, data=data: (sink(data), len(data))[1])
    items = core.collections.inventory(cid, core.workspace_id)["items"]
    for item in items:
        print(f"  {item['status']:10} {item['original_path']}")
    return [f"source.ingest.{item['run_id']}" for item in items if item["status"] == "STAGED"]


def plain(core: Any, shown: dict[str, Any], folder: Path) -> dict[str, Any]:
    from sai.models.schema import Capability, ModelRequest
    from sai.runtime.handbook import MAX_OUTPUT_TOKENS, TASK

    language, subject = shown["language"], shown["subject"]
    model = next(iter(shown["chain"]), None)
    ask = ONE_SENTENCE[language].format(about=ABOUT[language].format(subject) if subject else "")
    texts = [
        f"{p.name}\n\n{p.read_text(encoding='utf-8', errors='replace')}"
        for p in sorted(folder.iterdir())
        if p.is_file()
    ]
    request = ModelRequest(
        prompt="\n\n".join([ask, *texts]), capability=Capability.FAST.value, max_tokens=MAX_OUTPUT_TOKENS
    )
    response = core.router.generate_request(
        request, task_type=TASK, provider=shown["provider"], allow_fallback=False,
        only_providers=frozenset({shown["provider"]}), **({"model": model} if model else {}),
    )  # fmt: skip
    return {"text": response.text or "", "error": response.error, "model": response.model, "usage": response.usage,
            "seconds": round((response.latency_ms or 0) / 1000)}  # fmt: skip


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def run(folder: Path, out: Path, subject: str, language: str, plain_too: bool) -> int:
    from sai.runtime import handbook, handbook_store, server

    core = server._build_core(False)
    out.mkdir(parents=True, exist_ok=True)
    body: dict[str, Any] = {"source_ids": read_folder(core, folder), "subject": subject, "language": language}
    core.library_reorg.router = core.router
    route = core.library_reorg.route()
    shown = handbook.overview(core, route, body)
    if not shown.get("preview", {}).get("ok"):
        print(json.dumps(shown, ensure_ascii=False, indent=1))
        return 1
    shown = shown["preview"]
    print(f"provider {shown['provider']} {shown['chain']}, at most {shown['calls']} calls, plus 1 for the plain answer")
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope", "calls")}
    job = handbook.start(core, route, {**body, "consent": consent})["job"]
    last = None
    while job["state"] == "RUNNING":
        time.sleep(1)
        job = handbook.get_job(core.library, job["id"]) or job
        if (job["step"], job["done"]) != last:
            last = (job["step"], job["done"])
            print(time.strftime("%H:%M:%S"), job["step"], job["done"], "/", job["total"])
    (out / "store").mkdir(exist_ok=True)
    for name in (handbook_store.JOBS, handbook_store.BOOKS):
        shutil.copy(handbook_store.path(core.library, name), out / "store" / name)
    book = handbook.by_id(core, job["handbook_id"]) if job["handbook_id"] else None
    check: dict[str, Any] = {"job": job, "timings": handbook_store.jobs(core.library)[job["id"]]["calls"]}
    if book:
        (out / "handbook.md").write_text(book["body"] + "\n", encoding="utf-8")
        write_json(out / "handbook.json", book)
        names = (
            "status",
            "reasons",
            "provider",
            "models",
            "calls",
            "tokens",
            "quote_check",
            "sources",
            "not_used",
            "questions",
            "claims",
        )
        check |= {k: book[k] for k in names}
        marks = [" + ".join(p["marks"]) for p in book["passages"]]
        check["marks"] = {mark: marks.count(mark) for mark in sorted(set(marks))}
        check["recount"] = recount(core, book)
    write_json(out / "check.json", check)  # before the plain call, so its failure loses nothing
    if plain_too:
        answer = plain(core, shown, folder)
        (out / "one-sentence.md").write_text(answer.pop("text") + "\n", encoding="utf-8")
        write_json(out / "check.json", {**check, "one_sentence": answer})
    print(json.dumps({k: check.get(k) for k in ("status", "calls", "tokens", "marks", "recount")}, ensure_ascii=False))
    return 0 if book else 1


def recount(core: Any, book: dict[str, Any]) -> dict[str, int]:
    """The stored quotes again, looked up without the handbook's own check."""
    held = {s["id"]: {str(getattr(g, "id", None) or g["id"]): str(getattr(g, "text", None) or g["text"])
                      for g in core.library.segments(s["id"])} for s in book["sources"]}  # fmt: skip
    quotes = [c for p in book["passages"] for c in p["citations"] if c["by"] == "source"]
    return {
        "stored_quotes": len(quotes),
        "verbatim": sum(c["quote"] in held[c["source_id"]][c["segment_id"]] for c in quotes),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--subject", default="")
    parser.add_argument("--language", default="zh-TW", choices=sorted(ONE_SENTENCE))
    parser.add_argument("--no-plain", action="store_true", help="only the handbook")
    parser.add_argument("--in-root", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder, out = args.folder.resolve(), args.out.resolve()
    if not args.in_root:
        return spawn([str(folder), "--out", str(out), "--subject", args.subject, "--language", args.language,
                      *(["--no-plain"] if args.no_plain else [])])  # fmt: skip
    return run(folder, out, args.subject, args.language, not args.no_plain)


if __name__ == "__main__":
    raise SystemExit(main())
