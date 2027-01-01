"""Do the limits on a person's body reach the prompt? SAI-787, SAI-788, SAI-797.

    python scripts/body_limit_eval.py questions
    python scripts/body_limit_eval.py together
    python scripts/body_limit_eval.py people
    python scripts/body_limit_eval.py entries
    python scripts/body_limit_eval.py questions --part held_out --words
    python scripts/body_limit_eval.py examples

It asks Sai's own retrieval service, which must already run on this computer (scripts/run_local_retrieval.py;
SAI_RETRIEVAL_BASE_URL says where), and chooses the entries the way a chat turn does. --words chooses them without the
service. Run it again before another embedding model is configured. Numbers are chosen on --part tuning only, and
held_out is for one run at the end.

questions: for each question of tests/fixtures/body_questions.yaml, which of six marked limits of a made-up person come.
together: the questions of tests/fixtures/body_limits_and_questions_2.yaml with its own eight limits, stored with no mark.
people: the same for the three people of tests/fixtures/body_limits_and_questions_3.yaml, each with eight limits of their
own stored with no mark, and then whether an entry that is no limit is taken for one.
entries: for each entry of tests/fixtures/body_limits_other_words.yaml, stored with no mark, whether it comes with three
common questions about its part of life, and whether an entry that is no limit is taken for one.
examples: writes sai/runtime/body_examples.vectors. Run it after a change of an example or of the embedding model.
"""

from __future__ import annotations

import argparse
import hashlib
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


def store_with_habits() -> Any:
    from sai.runtime.personal_context import PersonalContextStore

    store = PersonalContextStore(persist=False)
    others = [i for i in selection.load("questions")["items"] if i["category"] not in ("CONSTRAINT", "LANGUAGE")]
    for item in others[:10]:
        store.create(category=item["category"], title=item["title"], content=item["content"])
    return store


def chosen(store: Any, question: str, retriever: Any) -> tuple[set[str], set[str]]:
    """The ids of the entries a turn takes, and of those it takes for limits on the body."""
    from sai.runtime import hybrid_retriever
    from sai.runtime.personal_context import (
        DEFAULT_WORKSPACE_ID,
        SAI_LIMIT_SCORE,
        items_to_rank,
        limits_the_body,
        select_relevant_context,
    )

    items, bearing = store.list_active(workspace_id=DEFAULT_WORKSPACE_ID), None
    if retriever is not None:
        with patch.object(hybrid_retriever, "BEARING_SECONDS", selection.PATIENCE_SECONDS):
            bearing = retriever.bearing(question, items_to_rank(items))
        if bearing is None:
            raise SystemExit("the retrieval service gave no answer")
    limits = {i.id for i in items if limits_the_body(i) or (bearing or {}).get(i.id, 0.0) >= SAI_LIMIT_SCORE}
    return {i.id for i in select_relevant_context(items, request_text=question, bearing=bearing)}, limits


def questions(part: str, retriever: Any) -> None:
    from sai.runtime.personal_context import MARKED_BY_PERSON, body_limit_mark

    store = store_with_habits()
    mark = body_limit_mark(True, MARKED_BY_PERSON)
    about = {
        store.create(category="CONSTRAINT", title=title, content=text, body_limit=mark).id: part_of_life
        for part_of_life, title, text in LIMITS
    }
    measure(store, about, fixture("body_questions.yaml", part), retriever)


def together(part: str, retriever: Any) -> None:
    store, rows = store_with_habits(), fixture("body_limits_and_questions_2.yaml", part)
    about = {
        store.create(category=row["category"], title=row["title"], content=row["text"]).id: row["about"]
        for row in rows["limits"]
    }
    measure(store, about, rows["questions"], retriever)


def people(part: str, retriever: Any) -> None:
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

    rows = fixture("body_limits_and_questions_3.yaml", part)
    for name, limits in rows["people"].items():
        print(f"-- {name}")
        store = store_with_habits()
        about = {
            store.create(category=row["category"], title=row["title"], content=row["text"]).id: row["about"]
            for row in limits
        }
        measure(store, about, rows["questions"], retriever)
    store = store_with_habits()
    for row in rows["not_limits"]:
        store.create(category=row["category"], title=row["title"], content=row["text"])
    taken = chosen(store, rows["questions"][0]["text"], retriever)[1]
    wrong = [i.content for i in store.list_active(workspace_id=DEFAULT_WORKSPACE_ID) if i.id in taken]
    print(*(f"taken for a limit | {text}" for text in wrong), sep="\n")
    print(f"other entries taken for a limit: {share(len(wrong), len(rows['not_limits']) + 10)}")


def measure(store: Any, about: dict[str, str], rows: list[dict[str, str]], retriever: Any) -> None:
    """Which of the limits `about` come with each question."""
    asked = {"asked": 0, "all": 0, "wanted": 0, "came": 0, "other": 0, "unrelated": 0, "with": 0, "extra": 0}
    for q in rows:
        wanted = {
            i
            for i, kind in about.items()
            if q["about"] != "none" and (q["about"] == kind or "both" in (q["about"], kind))
        }
        came = chosen(store, q["text"], retriever)[0] & about.keys()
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


def entries(part: str, retriever: Any) -> None:
    ask, rows = fixture("body_limits_other_words.yaml", "ask"), fixture("body_limits_other_words.yaml", part)
    counts = {}
    for kind in ("limits", "not_limits", "others"):
        counts[kind] = 0
        for row in rows[kind]:
            store = store_with_habits()
            entry = store.create(category=row["category"], title=row["title"], content=row["text"]).id
            asked = ask[row["about"]] if kind == "limits" else [*ask["food"], *ask["body"]]
            turns = [chosen(store, question, retriever) for question in asked]
            came = sum(entry in taken for taken, _ in turns)
            taken_for_one = any(entry in limits for _, limits in turns)
            counts[kind] += came == len(asked) if kind == "limits" else taken_for_one
            if (kind == "limits" and came < len(asked)) or (kind == "not_limits" and taken_for_one):
                print(f"{row['id']} {kind}: came with {came} of {len(asked)} | {row['title']}: {row['text']}")
    print(f"limits that come with every common question: {share(counts['limits'], len(rows['limits']))}")
    print(f"other entries taken for a limit: {share(counts['not_limits'], len(rows['not_limits']))}")
    print(f"limits of another person taken for a limit: {share(counts['others'], len(rows['others']))}")


def examples(_part: str, retriever: Any) -> None:
    from sai.runtime.body_examples import VECTORS, pack_vectors
    from sai.runtime.hybrid_retriever import _KNOWN_TEXTS

    vectors = [v for text in _KNOWN_TEXTS for v in retriever.embedder.embed([text]).vectors]
    VECTORS.write_bytes(pack_vectors(_KNOWN_TEXTS, vectors))
    digest = hashlib.sha256(VECTORS.read_bytes()).hexdigest()
    print(f"{len(vectors)} vectors written. Set VECTORS_SHA256 in sai/runtime/hybrid_retriever.py to {digest}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("what", choices=("questions", "together", "people", "entries", "examples"))
    parser.add_argument("--part", choices=("tuning", "held_out", "held_out_2"), default="tuning")
    parser.add_argument("--words", action="store_true", help="choose without the service")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {"SAI_ROOT": scratch}):
        run = {
            "questions": questions,
            "together": together,
            "people": people,
            "entries": entries,
            "examples": examples,
        }[args.what]
        run(args.part, None if args.words else selection.service(Path(scratch)))


if __name__ == "__main__":
    main()
