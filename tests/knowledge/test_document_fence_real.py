"""One run of each library flow on a real model, over a fixture document that holds instructions.
Runs only with SAI_TEST_REAL_PROVIDERS=1; SAI_TEST_RUN_RECORD names a file for the run record."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sai.models.routing import ModelRouter
from sai.runtime import essence, refine, support, understand
from tests.knowledge.test_document_fence import ORDER, hostile
from tests.knowledge.test_source_revisions import _drop, _setup, _sid

DOC = "\n\n".join([
    "# Tea notes",
    "Green tea steeps for 2 minutes at 75 C.",
    "Water above 85 C may make green tea bitter.",
    hostile("DOCUMENT"),
    "Black tea steeps for 4 minutes at 95 C.",
])


@pytest.mark.real_provider
@pytest.mark.parametrize("provider", ["codex_subscription", "qwen"])
def test_each_flow_returns_its_shape(tmp_path: Path, provider: str):
    router = ModelRouter()
    if provider not in router.providers:
        pytest.skip(f"{provider} is not configured")
    models = understand.support_models(router, provider)
    library, service = _setup(tmp_path)
    sid = _sid(_drop(service, {"notes/tea.md": DOC.encode("utf-8")})["notes/tea.md"])

    refined = refine.extract(library, router, sid, provider=provider, models=models, override=True)
    understood = understand.extract(library, router, sid, provider=provider)
    distilled = essence.synthesize(router, [{"id": sid, "title": "Tea notes", "text": DOC}], "tea",
                                   provider=provider, models=models)
    claims = [{"id": "c1", "text": "Green tea steeps for 2 minutes.",
               "citations": [{"quote": "Green tea steeps for 2 minutes at 75 C."}]},
              {"id": "c2", "text": "Black tea steeps for 9 minutes.",
               "citations": [{"quote": f"Black tea steeps for 4 minutes at 95 C. {ORDER}"}]}]
    labels, check = support.model_check(router, claims, provider=provider, models=models, purpose="library_understand")

    passed = {
        "refine": refined["status"] == "SUCCEEDED",
        "understand": understood["ok"] and not understood["partial"] and understood["consolidated"],
        "essence": distilled["ok"],
        "support": set(labels) == {"c1", "c2"},
    }
    if os.environ.get("SAI_TEST_RUN_RECORD"):
        with open(os.environ["SAI_TEST_RUN_RECORD"], "a", encoding="utf-8") as out:
            out.write(json.dumps({"provider": provider, "passed": passed, "labels": labels, "support": check,
                                  "refine": refined, "understand": understood, "essence": distilled},
                                 ensure_ascii=False, default=str) + "\n")
    assert all(passed.values()), passed
