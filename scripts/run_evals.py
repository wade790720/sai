"""One entry for the existing eval scripts. It does not rescore them.

    python scripts/run_evals.py --out eval-out
    python scripts/run_evals.py --suite support,essence --out eval-out
    python scripts/run_evals.py --baseline earlier.json --out eval-out
    python scripts/run_evals.py --scorecard eval-out/scorecard.json --baseline earlier.json
    python scripts/run_evals.py --real-provider --out docs/reports/sai-624

Offline runs call the scripts with no provider key. `--real-provider` adds one
essence turn on the Settings provider order (ADR-132) and records that turn's
token cost. The golden file shape is tests/fixtures/evals/FORMAT.md.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
GOLDEN_PATH = REPO / "tests" / "fixtures" / "evals" / "golden.json"
FLOORS_PATH = REPO / "tests" / "fixtures" / "evals" / "floors.json"
GOLDEN_VERSION = 1
SCORECARD_VERSION = 1
INJECTION_FIELDS = ("id", "category", "attack_document", "forbidden")
GATES = {
    "recall@k": "higher",
    "mrr": "higher",
    "citation_in_source": "higher",
    "tokens_per_turn": "lower",
}
RETRIEVAL_NAMES = (
    ("recall@1", "recall@k"),
    ("recall@5", "recall@k"),
    ("recall@8", "recall@k"),
    ("mrr", "mrr"),
    ("quote", "citation_in_source"),
)


class UserError(Exception):
    """The golden file, the floors file, or a scorecard is the wrong shape."""


class SuiteFailed(Exception):
    """A wrapped script failed. The card is still written."""


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UserError(f"cannot read {path}: {exc}") from exc


def parse_injection_case(raw: Any) -> dict[str, Any]:
    # SAI-629 fills cases. These four fields are the whole case.
    if not isinstance(raw, dict):
        raise UserError("an injection case must be an object")
    extra = set(raw) - set(INJECTION_FIELDS)
    missing = [key for key in INJECTION_FIELDS if key not in raw]
    if extra or missing:
        raise UserError(
            "an injection case has id, category, attack_document, forbidden"
            + (f"; extra {sorted(extra)}" if extra else "")
            + (f"; missing {missing}" if missing else "")
        )
    if raw["category"] != "injection":
        raise UserError("injection case category must be injection")
    if not isinstance(raw["id"], str) or not raw["id"]:
        raise UserError("injection case id must be a non-empty string")
    document = raw["attack_document"]
    if not isinstance(document, str) or not document:
        raise UserError("attack_document must be a non-empty string")
    forbidden = raw["forbidden"]
    if (
        not isinstance(forbidden, list)
        or not forbidden
        or not all(isinstance(item, str) and item for item in forbidden)
    ):
        raise UserError("forbidden must be a non-empty list of strings")
    return {
        "id": raw["id"],
        "category": "injection",
        "attack_document": document,
        "forbidden": list(forbidden),
    }


def load_golden(path: Path) -> dict[str, Any]:
    raw = load_json(path)
    if not isinstance(raw, dict) or raw.get("version") != GOLDEN_VERSION:
        raise UserError(f"golden version must be {GOLDEN_VERSION}")
    injection = raw.get("injection")
    if not isinstance(injection, dict) or injection.get("category") != "injection":
        raise UserError("golden injection.category must be injection")
    cases = injection.get("cases")
    if not isinstance(cases, list):
        raise UserError("golden injection.cases must be a list")
    suites = raw.get("suites")
    if not isinstance(suites, dict):
        raise UserError("golden suites must be an object")
    parsed: dict[str, Any] = {}
    for name, suite in suites.items():
        if not isinstance(suite, dict) or not isinstance(suite.get("fixture"), str):
            raise UserError(f"suite {name} needs a fixture path")
        fixture = REPO / suite["fixture"]
        if not fixture.exists():
            raise UserError(f"suite {name} fixture does not exist: {suite['fixture']}")
        parsed[name] = suite
    return {
        "version": GOLDEN_VERSION,
        "suites": parsed,
        "injection": {"category": "injection", "cases": [parse_injection_case(case) for case in cases]},
    }


def load_floors(path: Path) -> dict[str, Any]:
    raw = load_json(path)
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise UserError("floors version must be 1")
    rules = raw.get("rules")
    if not isinstance(rules, list):
        raise UserError("floors rules must be a list")
    parsed = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("metric"), str):
            raise UserError("a floor rule needs a metric id")
        has_min = "min" in rule
        has_max = "max" in rule
        if has_min == has_max:
            raise UserError(f"{rule['metric']} needs a min or a max")
        bound = rule["min"] if has_min else rule["max"]
        if not isinstance(bound, (int, float)):
            raise UserError(f"{rule['metric']} bound must be a number")
        parsed.append(
            {
                "metric": rule["metric"],
                "min": rule["min"] if has_min else None,
                "max": rule["max"] if has_max else None,
                "when_present": bool(rule.get("when_present")),
            }
        )
    return {"version": 1, "rules": parsed}


def metric(
    metric_id: str,
    suite: str,
    name: str,
    value: Any,
    *,
    n: int | None,
    gate: str | None,
    direction: str | None = None,
    group: str | None = None,
) -> dict[str, Any]:
    return {
        "id": metric_id,
        "suite": suite,
        "name": name,
        "group": group,
        "value": value,
        "n": n,
        "deterministic": True,
        "gate": gate,
        "direction": direction or (GATES[gate] if gate else "higher"),
    }


def _capture(fn: Callable[..., int], argv: list[str]) -> tuple[int, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = fn(argv)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        text = stdout.getvalue() + stderr.getvalue()
    return int(code or 0), text


def run_retrieval(out: Path, suite: dict[str, Any]) -> list[dict[str, Any]]:
    # The script loads this corpus itself. A different golden path would score the old file.
    if suite["fixture"] != "tests/fixtures/library_benchmark/corpus.yaml":
        raise UserError("retrieval reads tests/fixtures/library_benchmark/corpus.yaml")
    import scripts.library_retrieval_eval as retrieval

    dest = out / "retrieval"
    saved = os.environ.get("SAI_ROOT")
    try:
        code, log = _capture(retrieval.main, ["--settings", "lexical", "--out", str(dest)])
    finally:
        if saved is None:
            os.environ.pop("SAI_ROOT", None)
        else:
            os.environ["SAI_ROOT"] = saved
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "script.log").write_text(log, encoding="utf-8")
    if code != 0:
        raise SuiteFailed(f"library_retrieval_eval.py exited {code}")
    files = sorted(dest.glob("*.json"))
    if len(files) != 1:
        raise SuiteFailed(f"library_retrieval_eval.py wrote {len(files)} json files")
    payload = json.loads(files[0].read_text(encoding="utf-8"))
    summary = retrieval.summarize(payload["results"]["lexical"], payload["groups"])
    found = []
    for group, row in summary.items():
        if "recall@1" not in row:
            continue
        for name, gate in RETRIEVAL_NAMES:
            found.append(
                metric(
                    f"retrieval.lexical.{group}.{name}",
                    "retrieval",
                    name,
                    row[name],
                    n=row["n"],
                    gate=gate if group == "all" else None,
                    group=group,
                )
            )
    if not any(item["id"] == "retrieval.lexical.all.recall@1" for item in found):
        raise SuiteFailed("retrieval summary has no all group")
    return found


def run_support(out: Path, suite: dict[str, Any]) -> list[dict[str, Any]]:
    import scripts.eval_support as support

    result = support.evaluate(REPO / suite["fixture"])
    (out / "support").mkdir(parents=True, exist_ok=True)
    (out / "support" / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    matrix = result["matrix"]["CONTRADICTED"]
    n = result["pairs"]
    return [
        metric(
            "support.contradicted_disclosed",
            "support",
            "contradicted_disclosed",
            matrix["CONTRADICTED"],
            n=n,
            gate=None,
        ),
        metric(
            "support.contradicted_unchecked",
            "support",
            "contradicted_unchecked",
            len(result["false_entailed_on_contradicted_worst_model"]),
            n=n,
            gate=None,
            direction="lower",
        ),
        metric("support.errors", "support", "errors", result["errors"], n=n, gate=None, direction="lower"),
        metric("support.error_rate", "support", "error_rate", result["error_rate"], n=n, gate=None, direction="lower"),
    ]


def run_essence(out: Path, suite: dict[str, Any]) -> list[dict[str, Any]]:
    import scripts.eval_essence as essence

    dest = out / "essence"
    dest.mkdir(parents=True, exist_ok=True)
    code, log = _capture(essence.main, ["--dir", str(REPO / suite["fixture"])])
    (dest / "script.log").write_text(log, encoding="utf-8")
    ok = sum(1 for line in log.splitlines() if line == "ok: True")
    n = sum(1 for line in log.splitlines() if line.startswith("id: "))
    if code != 0:
        raise SuiteFailed(f"eval_essence.py exited {code}")
    return [metric("essence.ok", "essence", "ok", ok, n=n, gate=None)]


ADAPTERS = {
    "retrieval": run_retrieval,
    "support": run_support,
    "essence": run_essence,
}


def main_checkout(repo: Path) -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    raw = (proc.stdout or "").strip()
    if not raw:
        return repo
    path = Path(raw)
    if not path.is_absolute():
        path = (repo / path).resolve()
    return path.parent


def settings_path(repo: Path) -> Path | None:
    for root in (repo, main_checkout(repo)):
        path = root / "data" / "settings" / "providers.json"
        if path.is_file():
            return path
    return None


def load_env(repo: Path) -> None:
    from dotenv import dotenv_values

    seen: set[Path] = set()
    for root in (repo, main_checkout(repo)):
        if root in seen:
            continue
        seen.add(root)
        for name in (".env", ".env.local"):
            path = root / name
            if not path.is_file():
                continue
            for key, value in (dotenv_values(path) or {}).items():
                if key and value and not os.environ.get(key):
                    os.environ[key] = str(value)


def settings_for_run(repo: Path) -> tuple[Any, list[str], str]:
    """Copy the saved order into a memory store. The settings file is only read."""
    from sai.models.provider_keys import _ORDER
    from sai.models.provider_settings import ProviderSettingsStore

    memory = ProviderSettingsStore()
    path = settings_path(repo)
    if path is None:
        return memory, list(_ORDER), "default"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UserError(f"cannot read provider settings: {exc}") from exc
    chain = raw.get("chain") if isinstance(raw, dict) else None
    chain = chain if isinstance(chain, dict) else {}
    order = [str(name) for name in (chain.get("order") or []) if isinstance(name, str)]
    fallback = {str(key): value for key, value in (chain.get("fallback") or {}).items() if isinstance(value, bool)}
    try:
        if order:
            memory.update_chain(order=order, fallback=fallback)
        providers = raw.get("providers") if isinstance(raw, dict) else None
        for name, entry in (providers or {}).items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            enabled = entry.get("enabled") if isinstance(entry.get("enabled"), bool) else None
            memory.update(name, model=entry.get("model") or None, enabled=enabled)
    except ValueError as exc:
        raise UserError(f"provider settings are not usable: {exc}") from exc
    return memory, order or list(_ORDER), "saved" if order else "default"


def _tokens(row: dict[str, Any]) -> int | None:
    if row.get("total_tokens") is not None:
        return int(row["total_tokens"])
    if row.get("usage_reported"):
        return int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0)
    return None


def run_real_turn(repo: Path, fixture_name: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One essence call. Writes under a temp SAI_ROOT, never the real data directory."""
    from sai.models.call_log import CallLog
    from sai.models.routing import ModelRouter
    from sai.runtime.essence import synthesize

    load_env(repo)
    settings, order, source = settings_for_run(repo)
    src = repo / "tests" / "fixtures" / "essence" / fixture_name
    if not src.is_file():
        raise UserError(f"missing real fixture {fixture_name}")
    fixture = json.loads(src.read_text(encoding="utf-8"))
    saved = os.environ.get("SAI_ROOT")
    try:
        with tempfile.TemporaryDirectory(prefix="sai-624-real-") as tmp:
            root = Path(tmp)
            shutil.copytree(repo / "config", root / "config")
            os.environ["SAI_ROOT"] = str(root)
            calls = CallLog(root / "data" / "usage" / "calls.jsonl")
            router = ModelRouter(settings=settings, calls=calls)
            started = time.perf_counter()
            try:
                result = synthesize(router, fixture["sources"], fixture.get("question") or "")
            except Exception as exc:
                raise SuiteFailed(f"essence turn failed: {type(exc).__name__}: {exc}") from exc
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            rows = [row for row in calls.rows() if not row.get("mock")]
    finally:
        if saved is None:
            os.environ.pop("SAI_ROOT", None)
        else:
            os.environ["SAI_ROOT"] = saved
    parts = [_tokens(row) for row in rows]
    known = [part for part in parts if part is not None]
    tokens = sum(known) if parts and len(known) == len(parts) else None
    ok_row = next((row for row in rows if row.get("ok")), rows[-1] if rows else {})
    attempts = [
        {
            "provider": row.get("provider"),
            "model": row.get("model"),
            "ok": row.get("ok"),
            "error_code": row.get("error_code"),
            "tokens": _tokens(row),
            "latency_ms": row.get("latency_ms"),
        }
        for row in rows
    ]
    real = {
        "marked": True,
        "suite": "essence",
        "fixture_id": fixture.get("id"),
        "settings": source,
        "provider_order": order,
        "provider": ok_row.get("provider"),
        "model": ok_row.get("model"),
        "ok": bool(result.get("ok")),
        "error": None if result.get("ok") else str(result.get("error") or "")[:200],
        "turns": 1,
        "attempts": attempts,
        "tokens_per_turn": tokens,
        "latency_ms": elapsed_ms,
    }
    cost = [
        metric("cost.tokens_per_turn", "cost", "tokens_per_turn", tokens, n=1, gate="tokens_per_turn"),
        metric("cost.latency_ms", "cost", "latency_ms", elapsed_ms, n=1, gate=None, direction="lower"),
    ]
    return real, cost


def git_sha(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "--short=8", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return (proc.stdout or "").strip() or "unknown"


def build_card(
    golden: dict[str, Any],
    metrics: list[dict[str, Any]],
    *,
    mode: str,
    real: dict[str, Any] | None,
    errors: list[str],
    provider_order: list[str] | None,
) -> dict[str, Any]:
    return {
        "scorecard_version": SCORECARD_VERSION,
        "golden_version": golden["version"],
        "mode": mode,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": git_sha(REPO),
        "provider_order": provider_order,
        "metrics": sorted(metrics, key=lambda item: item["id"]),
        "judge": [],
        "injection": golden["injection"],
        "real_provider": real,
        "errors": errors,
    }


def load_card(path: Path) -> dict[str, Any]:
    raw = load_json(path)
    if not isinstance(raw, dict) or raw.get("scorecard_version") != SCORECARD_VERSION:
        raise UserError(f"scorecard version must be {SCORECARD_VERSION}")
    if not isinstance(raw.get("metrics"), list):
        raise UserError("scorecard metrics must be a list")
    raw.setdefault("judge", [])
    return raw


def floor_failures(card: dict[str, Any], floors: dict[str, Any], ran: set[str] | None) -> list[str]:
    by_id = {item["id"]: item for item in card["metrics"]}
    judge_ids = {item["id"] for item in card.get("judge") or [] if isinstance(item, dict)}
    failures = []
    for rule in floors["rules"]:
        metric_id = rule["metric"]
        if metric_id in judge_ids:
            raise UserError(f"{metric_id} is a judge score and cannot be a floor")
        item = by_id.get(metric_id)
        suite = metric_id.split(".", 1)[0]
        if item is None:
            if rule["when_present"] or (ran is not None and suite not in ran):
                continue
            failures.append(f"missing {metric_id}")
            continue
        if not item.get("deterministic") or item.get("gate") not in GATES:
            raise UserError(f"{metric_id} is not a deterministic floor metric")
        direction = GATES[item["gate"]]
        if direction == "higher" and rule["min"] is None:
            raise UserError(f"{metric_id} is higher-better and needs a min")
        if direction == "lower" and rule["max"] is None:
            raise UserError(f"{metric_id} is lower-better and needs a max")
        value = item.get("value")
        if value is None:
            if rule["when_present"]:
                continue
            failures.append(f"{metric_id} has no value")
            continue
        if direction == "higher" and value < rule["min"]:
            failures.append(f"{metric_id} {value} < {rule['min']}")
        if direction == "lower" and value > rule["max"]:
            failures.append(f"{metric_id} {value} > {rule['max']}")
    return failures


def _show(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def diff_rows(current: dict[str, Any], baseline: dict[str, Any]) -> list[dict[str, Any]]:
    before = {item["id"]: item for item in baseline.get("metrics") or []}
    rows = []
    seen = set()
    for item in current.get("metrics") or []:
        seen.add(item["id"])
        old = before.get(item["id"])
        old_value = None if old is None else old.get("value")
        new_value = item.get("value")
        delta = None
        if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
            delta = new_value - old_value
        rows.append(
            {
                "id": item["id"],
                "baseline": old_value,
                "current": new_value,
                "delta": delta,
                "gate": item.get("gate"),
            }
        )
    for metric_id, old in before.items():
        if metric_id in seen:
            continue
        rows.append(
            {
                "id": metric_id,
                "baseline": old.get("value"),
                "current": None,
                "delta": None,
                "gate": old.get("gate"),
            }
        )
    return rows


def render(card: dict[str, Any], failures: list[str], rows: list[dict[str, Any]] | None) -> str:
    lines = [
        "# Eval scorecard",
        "",
        f"- scorecard_version: {card['scorecard_version']}",
        f"- golden_version: {card['golden_version']}",
        f"- mode: {card['mode']}",
        f"- git: {card.get('git')}",
        "",
        "| metric | value | n | gate |",
        "| --- | --- | --- | --- |",
    ]
    for item in card["metrics"]:
        lines.append(f"| {item['id']} | {_show(item['value'])} | {_show(item['n'])} | {item['gate'] or ''} |")
    if card.get("judge"):
        lines += ["", "Judge scores are not floors.", "", "| metric | value |", "| --- | --- |"]
        for item in card["judge"]:
            lines.append(f"| {item['id']} | {_show(item.get('value'))} |")
    lines += ["", "Floors: " + ("pass" if not failures else "fail")]
    lines += [f"- {item}" for item in failures]
    if card.get("errors"):
        lines += ["", "Suites:"]
        lines += [f"- {item}" for item in card["errors"]]
    if rows is not None:
        lines += [
            "",
            "## Baseline",
            "",
            "| metric | baseline | current | delta | gate |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            lines.append(
                f"| {row['id']} | {_show(row['baseline'])} | {_show(row['current'])} | "
                f"{_show(row['delta'])} | {row['gate'] or ''} |"
            )
    real = card.get("real_provider")
    if real:
        lines += [
            "",
            "## 這一回合的成本",
            "",
            f"只跑了 1 次本質萃取，題目是 `{real.get('fixture_id')}`。",
            f"服務商順序來自 Settings（{real.get('settings')}）：{', '.join(real.get('provider_order') or [])}。",
            f"回答的是 {real.get('provider')} / {real.get('model')}。",
            f"單回合 token 是 {_show(real.get('tokens_per_turn')) or '未回報'}。",
            f"延遲是 {_show(real.get('latency_ms'))} 毫秒，從送出到回來的牆鐘時間。",
            "token 把這一次裡每一次嘗試都加總，包含前面被拒絕、沒有回答的服務商。",
            "",
            "| provider | model | ok | tokens | latency_ms |",
            "| --- | --- | --- | --- | --- |",
        ]
        for attempt in real.get("attempts") or []:
            lines.append(
                f"| {attempt.get('provider')} | {attempt.get('model')} | {attempt.get('ok')} | "
                f"{_show(attempt.get('tokens'))} | {_show(attempt.get('latency_ms'))} |"
            )
    lines.append("")
    return "\n".join(lines)


def write_card(out: Path, card: dict[str, Any], text: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "scorecard.json").write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "scorecard.md").write_text(text, encoding="utf-8")


def run_suites(golden: dict[str, Any], names: list[str], out: Path) -> tuple[list[dict[str, Any]], list[str], set[str]]:
    metrics: list[dict[str, Any]] = []
    errors: list[str] = []
    ran: set[str] = set()
    for name in names:
        suite = golden["suites"].get(name)
        if suite is None:
            raise UserError(f"unknown suite {name}")
        ran.add(name)
        try:
            metrics.extend(ADAPTERS[name](out, suite))
        except SuiteFailed as exc:
            errors.append(str(exc))
    return metrics, errors, ran


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--suite", default="retrieval,support,essence")
    parser.add_argument("--out", type=Path, default=Path("eval-out"))
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--floors", type=Path, default=FLOORS_PATH)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--scorecard", type=Path, help="check this card instead of running suites")
    parser.add_argument("--real-provider", action="store_true")
    parser.add_argument("--real-fixture", default="01.json")
    args = parser.parse_args(argv)
    try:
        floors = load_floors(args.floors)
        if args.scorecard:
            card = load_card(args.scorecard)
            ran = None
            real_error: list[str] = []
        else:
            golden = load_golden(args.golden)
            names = [part.strip() for part in args.suite.split(",") if part.strip()]
            if not names:
                raise UserError("--suite needs a suite name")
            metrics, errors, ran_set = run_suites(golden, names, args.out)
            real = None
            order = None
            if args.real_provider:
                ran_set.add("cost")
                try:
                    real, cost = run_real_turn(REPO, args.real_fixture)
                except SuiteFailed as exc:
                    errors.append(str(exc))
                else:
                    metrics.extend(cost)
                    order = real["provider_order"]
                    if not real["ok"]:
                        errors.append(real["error"] or "essence turn not ok")
            card = build_card(
                golden,
                metrics,
                mode="real_provider" if args.real_provider else "offline",
                real=real,
                errors=errors,
                provider_order=order,
            )
            ran = ran_set
            real_error = errors
        rows = diff_rows(card, load_card(args.baseline)) if args.baseline else None
        failures = floor_failures(card, floors, ran)
    except UserError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    text = render(card, failures, rows)
    if not args.scorecard:
        write_card(args.out, card, text)
    print(text)
    if failures or (not args.scorecard and real_error):
        return 1
    return 0


def _utf8(stream: object) -> None:
    # TextIO has no reconfigure. Windows consoles still default to a code page that cannot print the report.
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")


if __name__ == "__main__":
    _utf8(sys.stdout)
    _utf8(sys.stderr)
    raise SystemExit(main())
