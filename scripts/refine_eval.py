"""Run the refine pipeline on tests/fixtures/refine and score the drafts with the scripted rubric items.

  python scripts/refine_eval.py --mock --out DIR                      # MOCK router, no network
  python scripts/refine_eval.py --spawn --env-file PATH --out DIR     # real Qwen, scratch SAI_ROOT
  python scripts/refine_eval.py --spawn --provider codex_subscription --model gpt-6.1-sol --out DIR

--spawn reruns this script in a child process with SAI_ROOT set to a new temporary folder (a copy of
config/, an empty data/), SAI_REQUIRE_ISOLATED_ROOT=1, every *_API_KEY removed, and only DASHSCOPE_API_KEY
added from --env-file. The key is never written or printed. No server, no port. With --provider
codex_subscription the child also gets SAI_CODEX_SUBSCRIPTION=1 (the ChatGPT plan through the Codex CLI).

Only the model named by --model is called (no chain): a free-quota Qwen model, or the plan's model.
The run goes through refine.extract, so the clear-structure gate and Qwen's thinking-off apply as in the product.

Writes into DIR: runs/<fixture>.json (the stored result), drafts/<fixture>.md (the draft as a reader sees it,
with no pipeline label) and scores.json. The blind rubric items are scored separately (rubric.md).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sai.runtime.refine_structure import _field, has_clear_structure, sections_per_1k, skipped, structure_counts  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "refine"
WS = "workspace.local-default"
KEY_NAME = "DASHSCOPE_API_KEY"
DEFAULT_MODEL = "qwen3.8-flash"
#: fixture -> kind; messy sources get no structure, finished ones are the counter-examples.
KINDS = {
    "transcript_meeting.txt": "messy",
    "chat_log.txt": "messy",
    "transcript_committee.txt": "messy",  # SAI-420: three windows, self-written
    "loose_notes.md": "messy",
    "daily_notes.md": "messy",
    "finished_memo.md": "finished",
    "finished_guide.md": "finished",
    "finished_policy.md": "finished",
}
PROVIDERS = ("qwen", "codex_subscription")
FORMAL_NUMERALS = set("壹貳參肆伍陸柒捌玖拾佰仟")
MARKER = re.compile(r"\[\d+\]|\[\?\]")
LATIN = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*[A-Za-z0-9]|[A-Za-z]")
QUOTED = re.compile(r"「([^」]{2,40})」")


# -- the draft as a reader sees it ----------------------------------------------------------


def _table_md(block: dict[str, Any]) -> list[str]:
    """refine/2 table: rows of {cells, citations}; the first `header_rows` rows are the header."""
    rows = [r for r in block.get("rows") or [] if isinstance(r, dict) and r.get("cells")]
    if not rows:
        return []
    width = max(len(r["cells"]) for r in rows)

    def line(r: dict[str, Any]) -> str:
        cells = [str(c) for c in r["cells"]] + [""] * (width - len(r["cells"]))
        return "| " + " | ".join(cells) + f" | {_marks(r.get('citations'))}".rstrip()

    head = max(int(block.get("header_rows", 1) or 0), 1)
    return [line(r) for r in rows[:head]] + ["|" + "---|" * width] + [line(r) for r in rows[head:]]


def _marks(nums: Any) -> str:
    return "".join(f"[{n}]" for n in nums or [])


def render_body(result: dict[str, Any]) -> str:
    """The body (no key points) as markdown. refine/1: paragraphs. refine/2: sections of blocks."""
    body = result.get("body") or {}
    out: list[str] = []
    if body.get("sections") is not None:
        for section in body["sections"]:
            if section.get("heading"):
                out.append(f"## {section['heading']}")
            for block in section.get("blocks") or []:
                kind = block.get("kind")
                if kind == "list":
                    out.append("\n".join(f"- {i.get('text', '')} {_marks(i.get('citations'))}".rstrip()
                                         for i in block.get("items") or []))
                elif kind == "table":
                    lines = _table_md(block)
                    if lines:
                        out.append("\n".join(lines) + (f"\n\n{_marks(block.get('citations'))}"
                                                       if block.get("citations") else ""))
                else:
                    out.append(str(block.get("text") or ""))
    else:
        out = [str(p.get("text") or "") for p in body.get("paragraphs") or []]
    return "\n\n".join(x for x in out if x.strip()) + "\n"


def render_draft(result: dict[str, Any]) -> str:
    """Key points (refine/2 only), then the body. No pipeline, provider or model name."""
    head = ""
    points = result.get("key_points") or []
    if points:
        head = "重點\n\n" + "\n".join(f"* {p.get('text', '')} {_marks(p.get('citations'))}" for p in points) + "\n\n---\n\n"
    return head + render_body(result)


# -- scripted rubric items ------------------------------------------------------------------


def _segments_of_markdown(text: str) -> list[dict[str, Any]]:
    from sai.knowledge.ingestion.normalize import normalize_text
    from sai.knowledge.ingestion.segment import segment_text

    return [{"id": s.id, "text": s.text, "heading": s.heading} for s in segment_text(normalize_text(text), source_ref="draft")]


def structure_kept(source_counts: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """R1: headings, lists and tables of the draft body are not fewer than the source's (pass/fail).

    A skipped source has no draft: the reader sees the original, so nothing is lost. A refine/2 draft is
    counted on its blocks (`structure.draft`); `markdown` is the same count on the rendered body, where two
    lists next to each other read as one."""
    if result.get("mode") == "skipped":
        return {"pass": True, "short": [], "draft": None, "skipped": True}
    keys = ("headings", "lists", "list_items", "tables", "table_rows")
    rendered = structure_counts(_segments_of_markdown(render_body(result)))
    draft = (result.get("structure") or {}).get("draft") or rendered
    short = [k for k in ("headings", "lists", "tables") if draft[k] < source_counts[k]]
    return {"pass": not short, "short": short, "draft": {k: draft[k] for k in keys},
            "markdown": {k: rendered[k] for k in keys}}


def key_points(result: dict[str, Any]) -> dict[str, Any]:
    """R2 scripted part: 2 = 3 to 5 key points, each with a passing citation; 1 = some, not all of that; 0 = none.

    A skipped source shows its outline instead: 2 when every stored heading is there, in order, each with a segment."""
    if result.get("mode") == "skipped":
        items = result.get("outline") or []
        ok = bool(items) and all(i.get("segment_id") for i in items)
        return {"score": 2 if ok else 0, "count": len(items), "cited_ok": sum(1 for i in items if i.get("segment_id")),
                "outline": True}
    points = result.get("key_points") or []
    if not points:
        return {"score": 0, "count": 0, "cited_ok": 0}
    ok = sum(1 for p in points if p.get("label") != "INSUFFICIENT" and p.get("citations"))
    score = 2 if 3 <= len(points) <= 5 and ok == len(points) else 1
    return {"score": score, "count": len(points), "cited_ok": ok}


def _numeral_runs(text: str, is_numeral: Any) -> list[list[str]]:
    runs: list[list[str]] = []
    current: list[str] = []
    for ch in text + " ":
        if is_numeral(ch):
            current.append(ch)
        elif current:
            runs.append(current)
            current = []
    return runs


def new_facts(source_text: str, draft_text: str) -> dict[str, Any]:
    """R3 scripted part: numbers, Latin-letter names and 「」 terms of the draft that the source does not hold."""
    from sai.cognition.grounding import normalize
    from sai.runtime import understand_numbers as numbers

    text = MARKER.sub(" ", draft_text)
    # Whole numeral runs, Arabic and Chinese, compared whole: 5 is not held by 15, nor 百萬 by 三百萬. Runs, not
    # number spans: a span takes in neighbouring words (第三章說 vs 第三章：). A lone formal numeral inside a
    # word (參考, 隊伍, 收拾) is no number.
    held = {"".join(r) for r in _numeral_runs(source_text, numbers.is_numeral)}
    runs = {"".join(r) for r in _numeral_runs(text, numbers.is_numeral)}
    nums = sorted(r for r in runs if not (len(r) == 1 and r in FORMAL_NUMERALS) and r not in held)
    lower = source_text.lower()
    latin = sorted({w for w in LATIN.findall(text) if w.lower() not in lower})
    flat = normalize(source_text)
    quoted = sorted({q for q in QUOTED.findall(text) if normalize(q) not in flat})
    return {"pass": not (nums or latin or quoted), "numbers": nums, "latin": latin, "quoted": quoted}


def draft_text_all(result: dict[str, Any]) -> str:
    """Every word a reader sees: key points and body."""
    return render_draft(result)


def _calls(result: dict[str, Any]) -> dict[str, Any]:
    calls = [c for c in result.get("calls") or [] if not c.get("cached")]
    tin = sum(int((c.get("usage") or {}).get("input_tokens") or (c.get("usage") or {}).get("prompt_tokens") or 0) for c in calls)
    tout = sum(int((c.get("usage") or {}).get("output_tokens") or (c.get("usage") or {}).get("completion_tokens") or 0)
               for c in calls)
    secs = sum(float(c.get("latency_ms") or 0) for c in calls) / 1000
    return {"calls": len(calls), "errors": [c.get("error") for c in calls if c.get("error")],
            "input_tokens": tin, "output_tokens": tout, "seconds": round(secs, 1)}


def score(name: str, segments: list[Any], result: dict[str, Any]) -> dict[str, Any]:
    counts = structure_counts(segments)
    # Headings count as source text: a dated note keeps its date only in the heading (## 11/10).
    source_text = "\n".join(f"{_field(s, 'heading') or ''}\n{_field(s, 'text') or ''}" for s in segments)
    counts_r = result.get("counts") or {}
    return {
        "kind": KINDS.get(name),
        "settings": result.get("eval"),
        "status": result.get("status"),
        "pipeline": result.get("pipeline"),
        "source": {**counts, "sections_per_1k": sections_per_1k(counts), "clear_structure": has_clear_structure(segments)},
        "windows": counts_r.get("windows"),
        **_calls(result),
        "units": counts_r.get("units", counts_r.get("paragraphs")),
        "key_point_count": counts_r.get("key_points"),
        "carried": counts_r.get("carried"),
        "insufficient": counts_r.get("insufficient"),
        "omitted": counts_r.get("omitted"),
        "R1_structure_kept": structure_kept(counts, result),
        "R2_key_points": key_points(result),
        "R3_new_facts_script": new_facts(source_text, draft_text_all(result)),
        "refine2_mode": "skipped" if skipped(segments) else "rebuild",
    }


# -- running ---------------------------------------------------------------------------------


class MockRouter:
    """MOCK. One section per window, one paragraph per segment, quoting its first 20 characters."""

    _LINE = re.compile(r"^\[(segment\.\d{4})[^\]]*\] (.*)$", re.M)

    def __init__(self) -> None:
        self.providers = {"mock": SimpleNamespace(model="mock-a")}

    def generate_request(self, request, **kw):
        blocks = [{"kind": "paragraph", "text": text, "citations": [{"segment_id": sid, "quote": text[:20]}]}
                  for sid, text in self._LINE.findall(request.prompt.split("PART ", 1)[-1])]
        answer = {"key_points": [], "sections": [{"heading": "MOCK", "blocks": blocks}]}
        return SimpleNamespace(status="ok", text=json.dumps(answer, ensure_ascii=False),
                               provider=kw.get("provider", "mock"), model="mock-a",
                               usage={"input_tokens": 0, "output_tokens": 0})


class ReplayRouter:
    """No model. Answers each window with the model answer a run stored (answers/<fixture>.json), with its usage
    and latency, so the product's checks can be run again on the same answers."""

    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.providers: dict[str, Any] = {}
        self._by_phase = {str(a.get("phase")): a for a in answers if not a.get("bad")}

    def generate_request(self, request, **kw):
        if request.prompt.startswith("OUTLINE"):  # SAI-420 Arm B: the outline call, then one call per section
            row = self._by_phase["outline"]
        else:
            part = int(re.search(r"PART (\d+) OF", request.prompt).group(1)) - 1
            kind = "section" if "Section heading:" in request.prompt else "window"
            row = self._by_phase[f"{kind}:{part}"]
        return SimpleNamespace(status="ok", text=row["text"], provider=kw.get("provider"),
                               model=row.get("answered_model"), usage=row.get("usage"),
                               latency_ms=row.get("latency_ms"))


def ingest(work: Path, names: list[str]) -> tuple[Any, dict[str, str]]:
    from sai.knowledge.ingestion.collection import CollectionService
    from sai.knowledge.library import Library

    library = Library(WS, root=work / "k", staging_root=work / "s")
    service = CollectionService(root=work / "c", staging_root=work / "s")
    service.library = library
    cid = service.create(WS, "refine fixtures")["id"]
    for name in names:
        data = (FIXTURES / name).read_bytes()
        service.add_file(cid, WS, f"refine/{name}", lambda sink, data=data: (sink(data), len(data))[1])
    items = {i["original_path"]: i for i in service.inventory(cid, WS)["items"]}
    ids = {}
    for name in names:
        item = items.get(f"refine/{name}")
        if item and item.get("status") == "STAGED":
            ids[name] = f"source.ingest.{item['run_id']}"
    return library, ids


def run(out: Path, *, mock: bool, model: str, provider: str = "qwen", only: Optional[set[str]] = None,
        rescore: bool = False, override: bool = False, replay: bool = False) -> dict[str, Any]:
    from sai.runtime import refine

    names = [n for n in KINDS if not only or n in only]
    work = Path(tempfile.mkdtemp(prefix="sai418-"))
    try:
        library, ids = ingest(work, names)
        if mock or rescore or replay:
            router, provider, models = MockRouter(), "mock", ["mock-a"]
        else:
            from sai.models.routing import ModelRouter

            router, models = ModelRouter(), [model]
        (out / "runs").mkdir(parents=True, exist_ok=True)
        (out / "drafts").mkdir(parents=True, exist_ok=True)
        scores: dict[str, Any] = {"pipeline": refine.PIPELINE_VERSION, "provider": provider, "model": models[0],
                                  "mock": mock, "fixtures": {}}
        for name in names:
            sid = ids.get(name)
            if sid is None:
                scores["fixtures"][name] = {"error": "not_ingested"}
                continue
            segments = list(library.segments(sid))
            stem = Path(name).stem
            if rescore:  # score the stored run again; no model call
                result = json.loads((out / "runs" / f"{stem}.json").read_text(encoding="utf-8"))
                scores.update(pipeline=result.get("pipeline"), provider=result.get("provider"), model=result.get("model"),
                              mock=False)
            elif replay:  # the stored answers through today's product checks; no model call
                stored = json.loads((out / "runs" / f"{stem}.json").read_text(encoding="utf-8"))
                path = out / "answers" / f"{stem}.json"
                answers = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
                result = refine.extract(library, ReplayRouter(answers), sid, provider=str(stored.get("provider") or ""),
                                        models=list(stored.get("chain") or []), force=True,
                                        override=bool(stored.get("override")))
                result["eval"] = {**(stored.get("eval") or {}), "replayed": True}
                scores.update(pipeline=result.get("pipeline"), provider=stored.get("provider") or scores["provider"],
                              model=stored.get("model") or scores["model"], mock=False)
            else:
                result = refine.extract(library, router, sid, provider=provider, models=models, force=True,
                                        override=override)
                # How this run was made travels with it, so a rescore never guesses.
                timeout = getattr(router, "library_call_timeout_seconds", None)
                from sai.runtime.understand import thinking_off

                result["eval"] = {"thinking_off": thinking_off(provider, model, router),
                                  "call_timeout": timeout(refine.PURPOSE) if callable(timeout) else None}
                # The model's own answers, good and bad, so a draft can be traced to what the model wrote.
                answers = [r for r in refine._rows(library) if r.get("type") == "answer" and r.get("source_id") == sid]
                (out / "answers").mkdir(exist_ok=True)
                (out / "answers" / f"{stem}.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1),
                                                              encoding="utf-8")
            (out / "runs" / f"{stem}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            (out / "drafts" / f"{stem}.md").write_text(render_draft(result), encoding="utf-8")
            scores["fixtures"][name] = score(name, segments, result)
        (out / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")
        return scores
    finally:
        shutil.rmtree(work, ignore_errors=True)


def spawn(argv: list[str], env_file: Optional[Path], call_timeout: Optional[float] = None,
          provider: str = "qwen") -> int:
    root = Path(tempfile.mkdtemp(prefix="sai418-root-"))
    shutil.copytree(ROOT / "config", root / "config", dirs_exist_ok=True)
    if call_timeout:
        import yaml

        # Only the temporary copy changes: the repository config keeps its 120 s library floor.
        path = root / "config" / "models.yaml"
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
        cfg["library_call_timeout_seconds"] = call_timeout
        path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (root / "data").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(SAI_ROOT=str(root), SAI_REQUIRE_ISOLATED_ROOT="1", PYTHONIOENCODING="utf-8")
    if provider == "codex_subscription":
        env["SAI_CODEX_SUBSCRIPTION"] = "1"  # the route is off until switched on
    if env_file:
        from dotenv import dotenv_values

        value = dotenv_values(env_file).get(KEY_NAME)
        if value:
            env[KEY_NAME] = value
    child = [a for a in argv if a != "--spawn"]
    if "--env-file" in child:
        i = child.index("--env-file")
        del child[i:i + 2]
    try:
        return subprocess.call([sys.executable, "-u", str(Path(__file__).resolve()), *child], cwd=ROOT, env=env)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--spawn", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--only", default="", help="comma-separated fixture file names")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--provider", default="qwen", choices=PROVIDERS)
    parser.add_argument("--fixtures", type=Path, help="fixture folder (default tests/fixtures/refine); for an old run")
    parser.add_argument("--rescore", action="store_true", help="score DIR/runs/*.json again, no model call")
    parser.add_argument("--replay", action="store_true",
                        help="run DIR/answers through the product checks again (refine.extract), no model call")
    parser.add_argument("--override", action="store_true", help="「仍要提煉」: refine a source the gate would skip")
    parser.add_argument("--call-timeout", type=float, help="seconds per library call; only in the --spawn copy of config/")
    args = parser.parse_args(argv)
    if args.spawn:
        return spawn(argv, args.env_file, args.call_timeout, args.provider)
    only = {n for n in args.only.split(",") if n} or None
    if args.fixtures:
        global FIXTURES
        FIXTURES = args.fixtures.resolve()
    scores = run(args.out.resolve(), mock=args.mock, model=args.model, provider=args.provider, only=only,
                 rescore=args.rescore, override=args.override, replay=args.replay)
    print(json.dumps({n: {k: s.get(k) for k in ("status", "windows", "calls", "errors")}
                      for n, s in scores["fixtures"].items()}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
