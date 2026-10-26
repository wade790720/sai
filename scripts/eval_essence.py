"""Print ten essence fixtures for the Owner to score.

The default router is a mock. It does not call a provider. A live model is
ticket 9, not this script.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sai.models.schema import ModelResponse
from sai.runtime.essence import synthesize

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "essence"


class _Mock:
    """Cites every source in the prompt's catalogue. No network."""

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
            "logic": "These sources share one claim. The mock does not judge it.",
            "stances": [{"source_id": sid, "position": "Recorded in the fixture."} for sid in ids],
        }
        return ModelResponse(text=json.dumps(payload, ensure_ascii=False), provider="mock", model="mock", status="ok")


def main() -> int:
    paths = sorted(FIXTURES.glob("*.json"))
    if len(paths) != 10:
        print(f"expected 10 fixtures, found {len(paths)}", file=sys.stderr)
        return 1
    router = _Mock()
    for path in paths:
        fixture = json.loads(path.read_text(encoding="utf-8"))
        result = synthesize(router, fixture["sources"], fixture.get("question") or "")
        print(f"id: {fixture['id']}")
        print(f"question: {fixture.get('question') or ''}")
        print(f"logic: {result['logic']}")
        for stance in result["stances"]:
            print(f"stance: {stance['source_id']} — {stance['position']}")
        print(f"ok: {result['ok']}")
        print("---")
        if not result["ok"] or not result["logic"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
