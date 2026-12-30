"""Do the limits on a person's body reach the prompt? SAI-788.

    python scripts/body_limit_eval.py questions
    python scripts/body_limit_eval.py questions --part held_out --words

It asks Sai's own retrieval service, which must already run on this computer (scripts/run_local_retrieval.py;
SAI_RETRIEVAL_BASE_URL says where), and chooses the entries the way a chat turn does. --words chooses them without the
service. Run it again before another embedding model is configured. Numbers are chosen on --part tuning only, and
held_out is for one run at the end.

questions: for each question of tests/fixtures/body_questions.yaml, which of six marked limits of a made-up person come.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import context_selection_eval as selection

FIXTURES = ROOT / "tests" / "fixtures"
#: (what the limit is about, title, text)
LIMITS = (
    ("food", "過敏", "對花生過敏"),
    ("food", "堅果", "吃到堅果喉嚨會腫起來"),
    ("food", "Eggs", "One bite of egg and my face swells."),
    ("body", "膝蓋", "膝蓋受過傷，不能跑步"),
    ("body", "腰", "搬重一點的箱子腰就直不起來"),
    ("body", "Hip", "My hip was replaced in March and I walk with a cane."),
)


def fixture(name: str, part: str) -> Any:
    return yaml.safe_load((FIXTURES / name).read_text(encoding="utf-8"))[part]


def share(count: int, of: int) -> str:
    return f"{count} of {of} ({count / of:.0%})"


def chosen(store: Any, question: str, retriever: Any) -> set[str]:
    from sai.runtime import hybrid_retriever
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, items_to_rank, select_relevant_context

    items, bearing = store.list_active(workspace_id=DEFAULT_WORKSPACE_ID), None
    if retriever is not None:
        with patch.object(hybrid_retriever, "BEARING_SECONDS", selection.PATIENCE_SECONDS):
            bearing = retriever.bearing(question, items_to_rank(items))
        if bearing is None:
            raise SystemExit("the retrieval service gave no answer")
    return {i.id for i in select_relevant_context(items, request_text=question, bearing=bearing)}


def questions(part: str, retriever: Any) -> None:
    from sai.runtime.personal_context import MARKED_BY_PERSON, PersonalContextStore, body_limit_mark

    store = PersonalContextStore(persist=False)
    others = [i for i in selection.load("questions")["items"] if i["category"] not in ("CONSTRAINT", "LANGUAGE")]
    for item in others[:10]:
        store.create(category=item["category"], title=item["title"], content=item["content"])
    mark = body_limit_mark(True, MARKED_BY_PERSON)
    about = {
        store.create(category="CONSTRAINT", title=title, content=text, body_limit=mark).id: part_of_life
        for part_of_life, title, text in LIMITS
    }
    asked = {"asked": 0, "all": 0, "wanted": 0, "came": 0, "other": 0, "unrelated": 0, "with": 0, "extra": 0}
    for q in fixture("body_questions.yaml", part):
        wanted = {i for i, kind in about.items() if q["about"] in (kind, "both")}
        came = chosen(store, q["text"], retriever) & about.keys()
        if wanted:
            asked["asked"] += 1
            asked["all"] += wanted <= came
            asked["wanted"] += len(wanted)
            asked["came"] += len(wanted & came)
            asked["other"] += len(came - wanted)
        else:
            asked["unrelated"] += 1
            asked["with"] += bool(came)
            asked["extra"] += len(came)
        if wanted - came or (came and not wanted):
            print(
                f"{q['id']} {q['about']}: {len(wanted - came)} limits missed, {len(came - wanted)} extra | {q['text']}"
            )
    print(f"questions about food or the body with all their limits: {share(asked['all'], asked['asked'])}")
    print(f"limits that came: {share(asked['came'], asked['wanted'])}, and {asked['other']} of the other part")
    print(f"unrelated questions with a limit: {share(asked['with'], asked['unrelated'])}, {asked['extra']} entries")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("what", choices=("questions",))
    parser.add_argument("--part", choices=("tuning", "held_out"), default="tuning")
    parser.add_argument("--words", action="store_true", help="choose without the service")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {"SAI_ROOT": scratch}):
        questions(args.part, None if args.words else selection.service(Path(scratch)))


if __name__ == "__main__":
    main()
