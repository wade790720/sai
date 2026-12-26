"""Print essence fixtures for the Owner to score.

Without --live the router is a mock and calls no provider. --live uses
ModelRouter; keys come from the environment, never from this script.
--dir reads a directory outside the repo. The bundled fixtures stay synthetic.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from sai.models.schema import ModelResponse
from sai.runtime.essence import synthesize

if TYPE_CHECKING:
    from sai.models.routing import ModelRouter

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "essence"


class _Mock:

    def generate_request(self, request, **kwargs):
        ids = []
        for line in (request.prompt or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("id"):
                ids.append(row["id"])
        payload = {
            "logic": [{
                "text": "These sources share one claim. The mock does not judge it.",
                "source_ids": ids,
            }],
            "stances": [{"source_id": sid, "position": "Recorded in the fixture."} for sid in ids],
        }
        return ModelResponse(text=json.dumps(payload, ensure_ascii=False), provider="mock", model="mock", status="ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="use ModelRouter; keys stay in the environment")
    parser.add_argument("--dir", dest="directory", default="", help="fixture directory, instead of the bundled ten")
    args = parser.parse_args(argv)
    folder = Path(args.directory) if args.directory else FIXTURES
    paths = sorted(folder.glob("*.json"))
    if not args.directory and len(paths) != 10:
        print(f"expected 10 fixtures, found {len(paths)}", file=sys.stderr)
        return 1
    if not paths:
        print(f"no fixtures in {folder}", file=sys.stderr)
        return 1
    router: ModelRouter | _Mock
    if args.live:
        from sai.models.routing import ModelRouter

        router = ModelRouter()
    else:
        router = _Mock()
    for path in paths:
        fixture = json.loads(path.read_text(encoding="utf-8"))
        result = synthesize(router, fixture["sources"], fixture.get("question") or "")
        print(f"id: {fixture['id']}")
        print(f"question: {fixture.get('question') or ''}")
        for sentence in result["logic"]:
            print(f"logic: {sentence['text']}")
        for stance in result["stances"]:
            print(f"stance: {stance['source_id']} — {stance['position']}")
        print(f"ok: {result['ok']}")
        print("---")
        if not result["ok"] or not result["logic"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
