"""Generate the SAI-540 checked list from real search output.

    python docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py [--dead-search OUT]

Reads entries.tsv, dispositions.tsv, knip-triage.txt and lint-exhaustive-deps.txt
from this folder, searches the repo for each row, and writes
docs/reports/2026-12-09-sai-540-must-kill-check.md. With --dead-search it also
writes each name SAI-540 deleted, as found on origin/main and now, to OUT.

Exits 1 when an item of the 2026-11-22 report or its notes.md has no row, when a
row points at no item, when a row marked deleted still has a hit, or when a
row's fixing commit is not in HEAD or does not touch the row's file. The md is
left as it was then.
"""
import argparse
import functools
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / "docs/reports/2026-11-22-no-comments-run.md"
NOTES = ROOT / "docs/reports/2026-11-22-no-comments-run/notes.md"
OUT = HERE.parent / "2026-12-09-sai-540-must-kill-check.md"
HISTORY = ("docs/", "tests/fixtures/log_corrections_executions.jsonl", "ui/src/generated/")
CODE = ("sai", "scripts", "tests", "ui", "extension", "desktop", ".cursor", ".github", "config", "pyproject.toml")

# notes.md has no item markup. A bullet of the wave-1 priority list or of the
# blind-except section is one item. Elsewhere a bullet holds several clauses
# split by "; " or ". "; every clause from MUST KILL or CHECK onwards is an
# item, and so is an earlier clause that flags a finding. HOLD text is not
# part of the MUST KILL list, and clauses that record an edit the batch made
# are not findings.
STARTS = re.compile(r"MUST KILL|\bCHECK\b")
FLAGS = re.compile(r"REAL BUG|real CSS bug|\bfinding\b|lint check|check oxlint|[Rr]isk|Inconsistency")
EDITS = re.compile(r"^(Also fixed|Removed|Data-table comments|easy to restore|Kept platform notes)")


def clauses(text: str) -> list[str]:
    out, cur, depth, code, i = [], "", 0, False, 0
    while i < len(text):
        c = text[i]
        code ^= c == "`"
        if not code:
            depth += (c in "([") - (c in ")]")
        if not code and depth == 0 and c in ";." and text[i + 1:i + 2] in (" ", ""):
            out.append(cur.strip())
            cur, i = "", i + 2
            continue
        cur += c
        i += 1
    return [c for c in [*out, cur.strip()] if c]


def notes_items() -> dict[str, str]:
    items, block = {}, ""
    for n, line in enumerate(NOTES.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("#"):
            block = "whole" if line.startswith("## Blind") else ""
            continue
        if line.startswith("HOLD ("):
            block = "hold"
        elif line.startswith("Priority MUST KILL"):
            block = "whole"
            continue
        elif not line.strip() and block == "hold":
            block = ""
        if block == "hold" or not line.strip():
            continue
        if block == "whole" and line.startswith("- "):
            items[f"notes:{n}#1"] = line[2:]
            continue
        body = re.sub(r"^- (b\d+ [^:]*: )?", "", line).split(" HOLD ")[0]
        k, on = 0, False
        for c in clauses(body):
            on = on or bool(STARTS.search(c))
            if FLAGS.search(c) or (on and not EDITS.match(c)):
                k += 1
                items[f"notes:{n}#{k}"] = c
    return items


def source_items() -> dict[str, str]:
    """Bullets under 需要優先處理 and 其餘 MUST KILL, minus the group labels that end in ：,
    and the bullets of 不一致與限制 that name a file."""
    items, section = {}, ""
    for n, line in enumerate(SOURCE.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("## "):
            section = line[3:]
            continue
        if not line.lstrip().startswith("- ") or line.rstrip().endswith("："):
            continue
        if section in ("需要優先處理", "其餘 MUST KILL") or (
                section == "不一致與限制" and re.search(r"`[^`]*(/|\.py\b)[^`]*`", line)):
            items[f"report:{n}#1"] = line.strip()[2:]
    return items


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    ).stdout


def fixed_by(commit: str, paths: list[str]) -> bool:
    ancestor = (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=ROOT, capture_output=True, check=False
        ).returncode
        == 0
    )
    files = [p for p in paths if not p.startswith("@")]
    return ancestor and bool(git("show", "--name-only", "--format=", commit, "--", *files).strip())


@functools.cache
def tracked(path: str) -> tuple[str, ...]:
    return tuple(git("ls-files", "--", path).splitlines())


_text: dict[str, list[str]] = {}


def lines(f: str) -> list[str]:
    if f not in _text:
        try:
            _text[f] = (HERE / f[1:] if f.startswith("@") else ROOT / f).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, FileNotFoundError):
            _text[f] = []
    return _text[f]


def search(paths: list[str], needle: str) -> list[str]:
    """A path that starts with @ is a check output saved in this folder, not a repo file."""
    rx = re.compile(needle)
    found = []
    for p in paths:
        for f in [p] if p.startswith("@") else tracked(p):
            if f.startswith(HISTORY) and not p.startswith(HISTORY):
                continue
            found += [f"{f}:{n}" for n, line in enumerate(lines(f), 1) if rx.search(line)]
    return found


def where(hits: list[str]) -> str:
    return "、".join(f"`{h}`" for h in hits[:3]) + (f" 等 {len(hits)} 處" if len(hits) > 3 else "")


def cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def tsv(name: str) -> list[list[str]]:
    rows = (HERE / name).read_text(encoding="utf-8").splitlines()
    width = len(rows[0].split("\t"))
    return [(r.split("\t") + [""] * width)[:width] for r in rows[1:] if r.strip()]


def list_rows(items: dict[str, str], errors: list[str], counts: dict[str, int]) -> list[str]:
    out, seen = [], set()
    for rid, src, path, needle, kind, fixed, override, part, probe in tsv("entries.tsv"):
        if rid in seen:
            errors.append(f"{rid}: duplicate id")
        seen.add(rid)
        if src not in items:
            errors.append(f"{rid}: {src} is not an item of the report or notes.md")
        paths = path.split(",")
        hits = search(paths, needle) if needle else []
        moved = search(list(CODE), needle) if needle and not hits else []
        if fixed and fixed != "SAI-540" and not fixed_by(fixed, paths):
            errors.append(f"{rid}: commit {fixed} is not in HEAD or does not touch {path}")
        note = ""
        if override:
            status, note = override.split("|", 1)
        elif not needle:
            status = "?"
            errors.append(f"{rid}: no needle and no override")
        elif fixed == "SAI-540":
            status, note = "已修", "本工單刪除"
            if hits or moved:
                errors.append(f"{rid}: deleted but still found at {(hits or moved)[:3]}")
        elif fixed:
            status, note = "已修", f"commit {fixed[:8]}"
        elif hits:
            status = "還在"
        elif moved:
            status, note, hits = "還在", "已搬離原檔，名稱還在", moved
        elif not any(p.startswith("@") or tracked(p) for p in paths):
            status, note = "已修", "檔案已不存在，全樹也搜尋不到"
        else:
            status, note = "已修", "全樹已搜尋不到"
        if probe:
            res = subprocess.run(
                [sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
            )
            note += f"；實測 `{probe}` 輸出 `{res.stdout.strip() or res.stderr.strip()[-120:]}`"
        counts[status] = counts.get(status, 0) + 1
        item = items.get(src, "")
        if part:
            item += f"（本列核對：{part}）"
        loc = where(hits) if hits else "—"
        out.append(f"| {rid} | {src} | {kind} | {status} | {cell(loc)} | {cell(item)} | {cell(note)} |")
    covered = {r[1] for r in tsv("entries.tsv")}
    for key in items:
        if key not in covered:
            errors.append(f"{key}: no row: {items[key][:80]}")
    return out


def tool_rows(errors: list[str], counts: dict[str, int], deleted: list[tuple[str, str]]) -> list[str]:
    disp = {(r[1], r[2]): r[3:] for r in tsv("dispositions.tsv")}
    out = []
    for line in (HERE / "knip-triage.txt").read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if parts[0] not in ("LOCAL", "DEAD", "CHECK", "FILE", "OTHER"):
            continue
        if parts[0] == "FILE":
            name, path = Path(parts[1]).name, parts[1]
        elif parts[0] == "OTHER":
            name = parts[1].split()[0]
            path = "ui/" + parts[1].split()[1].split(":")[0]
        else:
            name, path = parts[1], parts[2]
        alive = bool(git("ls-files", "--", path).strip())
        now = search([path], rf"\b{re.escape(name)}\b") if alive and parts[0] != "FILE" else []
        if (name, path) in disp:
            status, reason = disp[(name, path)]
        elif parts[0] in ("LOCAL", "DEAD") and not now:
            status, reason = "已修", "本工單刪除"
        elif parts[0] == "LOCAL":
            status, reason = "還在", f"本檔內仍使用（{len(now)} 處），只多了 export，不是死碼"
        else:
            status, reason = "?", "沒有處置"
            errors.append(f"knip {name} {path}: no disposition")
        if status == "已修":
            if (alive if parts[0] == "FILE" else now):
                errors.append(f"knip {name} {path}: marked deleted but still present")
            if not path.endswith("/index.ts"):  # a removed re-export: the symbol itself stays in use
                deleted.append((name, path))
        if path.startswith("ui/src/features/dev-docs/") and status == "還在":
            reason += "；ui/src/features/dev-docs/ 是保護路徑"
        counts[f"knip {status}"] = counts.get(f"knip {status}", 0) + 1
        out.append(f"| knip | `{name}` | `{path}` | {status} | {cell(reason)} |")
    for (name, path), (status, reason) in disp.items():
        if path.startswith("sai/"):
            if status == "已修" and search([path], rf"\b{re.escape(name)}\b"):
                errors.append(f"vulture {name}: still present")
            if status == "已修":
                deleted.append((name, path))
            counts[f"vulture {status}"] = counts.get(f"vulture {status}", 0) + 1
            out.append(f"| vulture | `{name}` | `{path}` | {status} | {cell(reason)} |")
    return out


def write_dead_search(out: Path, names: list[tuple[str, str]], errors: list[str]) -> None:
    excl = [f":!{s.rstrip('/')}" for s in HISTORY]
    with out.open("w", encoding="utf-8") as fh:
        fh.write("Each deleted name: `git grep -n -w -F <name>` over the whole tree on origin/main, then now.\n"
                 "History files (docs/, the LOG fixture copy) are left out; they record the past.\n")
        for name, path in names:
            before = git("grep", "-n", "-w", "-F", name, "origin/main", "--", ".", *excl).splitlines()
            after = git("grep", "-n", "-w", "-F", name, "--", ".", *excl).splitlines()
            if name == "emit":  # a common word: only its use in runtimeConnection.ts counts
                before = [h for h in before if ":ui/src/lib/runtimeConnection.ts:" in h]
                after = [h for h in after if h.startswith("ui/src/lib/runtimeConnection.ts")]
            fh.write(f"\n=== {name} (from {path})\n--- origin/main ({len(before)})\n")
            fh.writelines(h[:300] + "\n" for h in before)
            fh.write(f"--- now ({len(after)})\n")
            fh.writelines(h[:300] + "\n" for h in after)
            if after:
                errors.append(f"dead-search {name}: still found {after[:3]}")


DELETED = [("_numbers_agree", "sai/runtime/understand.py"), ("_format_knowledge", "sai/runtime/context.py"),
           ("ExtractionProvider", "sai/knowledge/ingestion/extract.py"),
           ("NEEDS_SHELF_REASON", "sai/runtime/domain_formation.py"),
           ("DEFAULT_HIGH_MODEL", "sai/models/providers/openai.py"),
           ("FALLBACKABLE_ERRORS", "sai/models/schema.py"), ("_backfill_history", "scripts/_backfill_history.py"),
           ("claimsOf", "ui/src/features/sai-home/knowledge/model.ts"),
           ("looseClaims", "ui/src/features/sai-home/knowledge/model.ts"),
           ("KClaim", "ui/src/features/sai-home/knowledge/model.ts"),
           ("sn-spin", "ui/src/features/sai-home/shell/sai-home-next.css"),
           ("sn-orbit", "ui/src/features/sai-home/shell/sai-home-next.css"),
           ("sn-rot", "ui/src/features/sai-home/shell/sai-home-next.css"),
           ("sn-leave", "ui/src/features/sai-home/shell/sai-home-next.css"),
           ("PROCESS_LABEL", "ui/src/lib/runtimeConnection.ts"),
           ("CONNECTION_LABEL", "ui/src/lib/runtimeConnection.ts"),
           ("emit", "ui/src/lib/runtimeConnection.ts")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dead-search", type=Path, help="also write the search of each deleted name on origin/main and now; "
                         "only meaningful before SAI-540 is on main")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    errors: list[str] = []
    counts: dict[str, int] = {}
    items = {**source_items(), **notes_items()}
    rows = list_rows(items, errors, counts)
    deleted = list(DELETED)
    tools = tool_rows(errors, counts, deleted)
    if args.dead_search:
        write_dead_search(args.dead_search, deleted, errors)
    n_notes = sum(k.startswith("notes:") for k in items)
    summary = "、".join(f"{k} {v}" for k, v in sorted(counts.items()))
    md = f"""# SAI-540：2026-11-22 MUST KILL 清單核對

這份清單由 `docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 產生，不是手填的。在 repo 根目錄跑 `python docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 會重寫這個檔案。

腳本先從 [2026-11-22 報告](2026-11-22-no-comments-run.md) 和 [notes.md](2026-11-22-no-comments-run/notes.md) 取出每一條，再讀同一個資料夾的 `entries.tsv`。每一列對到一條，寫著要搜尋的名稱和路徑。有一條沒有列，或一列對不到任何一條，腳本就 exit 1。

怎麼算一條：

- 報告「需要優先處理」和「其餘 MUST KILL」底下的每個項目符號是一條，「不一致與限制」底下指名檔案的項目符號也是一條，報告共 {len(items) - n_notes} 條。報告的 HOLD 一節不算，那裡是沒有查證的外部規則，原文保留，不是要刪的東西。
- notes.md 第 1 波優先清單和最後一段 blind except 的每個項目符號是一條。其他項目符號依「；」和「。」切開，從 MUST KILL 或 CHECK 起的每一句是一條，前面標了 REAL BUG、finding、lint check、risk 或 Inconsistency 的句子也是一條。記錄當時做了什麼修改的句子不算。HOLD 是保留的外部規則，不在 MUST KILL 清單裡，不算。notes.md 共 {n_notes} 條。
- 同一條提到好幾個檔案或名稱時，分成好幾列，說明欄寫這一列核對哪一個。

狀態的意思：

- 已修：本工單刪除、在標出的 commit 修過，或名稱在原檔和全樹都搜尋不到，或沒有可搜尋名稱、人工核對後原因寫在說明欄。
- 還在：搜尋得到，問題還在。名稱搬到別的檔案也算還在，目前位置寫新的檔案。
- 不成立：核對後原本的說法不對，原因寫在說明欄。

搜尋只看名稱在不在，不看行為有沒有改。沒有可搜尋名稱的條目由人工核對，狀態和原因寫在說明欄。目前位置欄的 `@檔名` 指這個資料夾裡存下來的檢查輸出，例如 `npm run lint` 的 exhaustive-deps 警告。

原報告說「全部加起來大約 400 條」，那個數字包含各批回報裡逐條列出的項目。那些批次回報沒有進 repo，能核對的是報告和 notes.md 裡的 {len(items)} 條，共 {len(rows)} 列。

統計：{summary}。

## 清單

| ID | 來源 | 類別 | 狀態 | 目前位置 | 原條目 | 說明 |
|---|---|---|---|---|---|---|
{chr(10).join(rows)}

## vulture 與 knip

`uvx vulture sai --min-confidence 80` 和 `npx --yes knip`（在 `ui/` 跑）刪除前的每一筆，分類結果在 `knip-triage.txt`。LOCAL 是 knip 說沒人匯入、但本檔內還在用的名稱，只是多了 `export`，這次不動。

| 工具 | 名稱 | 檔案 | 狀態 | 處置 |
|---|---|---|---|---|
{chr(10).join(tools)}
"""
    if not errors:
        OUT.write_text(md, encoding="utf-8", newline="\n")
    print(f"items {len(items)} (report {len(items) - n_notes}, notes {n_notes}), rows {len(rows)}")
    print(summary)
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
