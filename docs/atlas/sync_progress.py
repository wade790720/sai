"""Refresh the ROADMAP snapshot inside sai-atlas.html.

The page keeps one JSON block, <script type="application/json" id="progress">:
  cards   - card id -> ROADMAP ids (r), the card's own items (g: [text, d|h|t, ticket]), extra tickets (k). Edited by hand.
  tickets - ticket id -> Notion status (s) and link (u). Edited by hand from Notion.
  roadmap - written by this script from docs/source/ROADMAP.yaml.
  asOf    - written by this script: commit and date.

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
BLOCK = re.compile(r'(<script type="application/json" id="progress">)(.*?)(</script>)', re.S)


def ticket_id(t):
    return t["id"] if isinstance(t, dict) else t


def main() -> int:
    nodes = yaml.safe_load((ROOT / "docs" / "source" / "ROADMAP.yaml").read_text(encoding="utf-8"))["nodes"]
    roadmap = {
        n["id"]: {"t": n["title"], "s": n["status"], "h": n["horizon"], "k": [ticket_id(t) for t in n.get("tickets") or []]}
        for n in nodes
    }
    html = PAGE.read_text(encoding="utf-8")
    m = BLOCK.search(html)
    if not m:
        print("no progress block in", PAGE)
        return 1
    prog = json.loads(m.group(2))
    missing = sorted({f"{card}: {r}" for card, c in prog["cards"].items() for r in c.get("r", []) if r not in roadmap})
    if missing:
        print("cards point at ROADMAP ids that do not exist:\n  " + "\n  ".join(missing))
        return 1
    commit = subprocess.run(["git", "rev-parse", "--short=8", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    prog["roadmap"] = roadmap
    prog["asOf"] = {"commit": commit, "date": datetime.date.today().isoformat()}
    unknown = sorted({t for r in roadmap.values() for t in r["k"]} - set(prog["tickets"]))
    body = json.dumps(prog, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    PAGE.write_text(html[: m.start(2)] + body + html[m.end(2):], encoding="utf-8", newline="")
    print(f"ok: {len(roadmap)} ROADMAP items, {len(prog['cards'])} cards, as of {commit}")
    if unknown:
        print("tickets without a Notion link (shown as plain labels):", " ".join(unknown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
