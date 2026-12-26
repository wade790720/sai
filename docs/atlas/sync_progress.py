"""Write the ROADMAP view inside sai-atlas.html.

ROADMAP.yaml is the one list of progress. The page keeps one JSON block, <script type="application/json" id="progress">:
  cards     - card id -> ROADMAP ids (r), extra tickets (k), related cards (rel). Edited by hand; a card holds no items.
  tickets   - ticket id -> Notion status (s), link (u) and number (n). Edited by hand from Notion.
  roadmap   - written by this script: node id -> title, status, horizon, tickets, scenarios and items.
  scenarios - written by this script: [id, title, summary] for S01-S08 and base.
  asOf      - written by this script: commit and date.

Run from the repository root after ROADMAP.yaml changes:
  python docs/atlas/sync_progress.py
"""

import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs" / "atlas" / "sai-atlas.html"
BLOCK = re.compile(r'(<script type="application/json" id="progress">)(.*?)(</script>)', re.DOTALL)
STATE = {"done": "d", "half": "h", "todo": "t"}


def ticket_id(t):
    return t["id"] if isinstance(t, dict) else t


def snapshot(node: dict) -> dict:
    items = [[i["text"], STATE[i["state"]], i.get("ticket", ""), i.get("version", "")] for i in node.get("items") or []]
    return {
        "t": node["title"],
        "s": node["status"],
        "h": node["horizon"],
        "sc": node["scenarios"],
        "k": [ticket_id(t) for t in node.get("tickets") or []],
        "i": items,
    }


def check_cards(cards: dict, roadmap: dict) -> list[str]:
    errors = [
        f"card {card}: has its own items (g); move them to a ROADMAP node's items"
        for card, c in cards.items()
        if "g" in c
    ]
    errors += [
        f"card {card}: r '{r}' is not a ROADMAP node"
        for card, c in cards.items()
        for r in c.get("r", [])
        if r not in roadmap
    ]
    return errors


def main() -> int:
    doc = yaml.safe_load((ROOT / "docs" / "source" / "ROADMAP.yaml").read_text(encoding="utf-8"))
    roadmap = {n["id"]: snapshot(n) for n in doc["nodes"]}
    html = PAGE.read_text(encoding="utf-8")
    m = BLOCK.search(html)
    if not m:
        print("no progress block in", PAGE)
        return 1
    prog = json.loads(m.group(2))
    errors = check_cards(prog["cards"], roadmap)
    if errors:
        print("\n".join(errors))
        return 1
    commit = subprocess.run(
        ["git", "rev-parse", "--short=8", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    prog["roadmap"] = roadmap
    prog["scenarios"] = [[s["id"], s["title"], s["summary"]] for s in doc["scenarios"]]
    prog["asOf"] = {"commit": commit, "date": datetime.date.today().isoformat()}
    known = set(prog["tickets"]) | {f"SAI-{t['n']}" for t in prog["tickets"].values() if t.get("n")}
    unknown = sorted({t for r in roadmap.values() for t in r["k"] + [i[2] for i in r["i"] if i[2]]} - known)
    body = json.dumps(prog, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    PAGE.write_text(html[: m.start(2)] + body + html[m.end(2) :], encoding="utf-8", newline="")
    items = sum(len(r["i"]) for r in roadmap.values())
    print(f"ok: {len(roadmap)} ROADMAP nodes, {items} items, {len(prog['cards'])} cards, as of {commit}")
    if unknown:
        print("tickets without a Notion link (shown as plain labels):", " ".join(unknown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
