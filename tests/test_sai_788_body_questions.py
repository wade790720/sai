"""SAI-788. A question that never says it is about food or the body still brings the limits on the person's body that it
touches, because it stands close to other requests of its kind. The retrieval service is a fake, and the entries are
made up. How well the real one knows such questions is measured by scripts/body_limit_eval.py."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from sai.models.embedding import Embedded
from sai.runtime.body_examples import QUESTIONS
from sai.runtime.hybrid_retriever import _KNOWN_TEXTS, EXAMPLES_BATCH
from sai.runtime.personal_context import PersonalContextStore, body_limit_mark, items_to_rank, select_relevant_context
from tests.test_sai_735_context_by_meaning import ASKS, WORKSPACE, Service, _retriever

pytestmark = pytest.mark.quick

NUTS, KNEE = "晚餐避開堅果，花生也是", "膝蓋不能蹲"
#: How close a question stands to the examples of eating, of using the body, and of the rest.
CLOSE = {
    "今天慶生，想點一個蛋糕配一杯調酒": (0.6, 0.1, 0.5),
    "油漆天花板要怎麼做比較快？": (0.1, 0.6, 0.5),
    "兩天一夜的露營，吃的和活動幫我排一下": (0.6, 0.56, 0.3),
    "幫部落格取五個名字": (0.4, 0.1, 0.6),
}


class Asked(Service):
    def _vector(self, text: str) -> list[float]:
        for question, close in CLOSE.items():
            if question in text:
                vector = [0.0] * self.dim
                vector[ASKS : ASKS + 3] = close
                return vector
        return super()._vector(text)


def _come(service: Service, question: str) -> set[str]:
    store = PersonalContextStore(persist=False)
    for text in (NUTS, KNEE):
        store.create(
            category="CONSTRAINT", title="", content=text, workspace_id=WORKSPACE, body_limit=body_limit_mark(True, "person")
        )  # fmt: skip
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = _retriever(service).bearing(question, items_to_rank(items))
    assert bearing is not None
    return {i.content for i in select_relevant_context(items, request_text=question, bearing=bearing)}


@pytest.mark.parametrize(("question", "limits"), list(zip(CLOSE, ({NUTS}, {KNEE}, {NUTS, KNEE}, set()), strict=True)))
def test_a_question_brings_the_limits_of_the_requests_it_stands_close_to(question, limits) -> None:
    assert _come(Asked(), question) == limits


def test_the_examples_go_out_once_in_small_calls_and_the_question_once() -> None:
    calls: list[list[str]] = []

    class Counted(Asked):
        def embed(self, texts: list[str]) -> Embedded:
            calls.append(texts)
            return super().embed(texts)

    question = next(iter(CLOSE))
    _come(Counted(), question)
    sent = [text for call in calls for text in call]
    assert all(sent.count(text) == 1 for text in _KNOWN_TEXTS) and sum(question in text for text in sent) == 1
    assert max(map(len, calls)) == EXAMPLES_BATCH


def test_the_examples_are_not_the_questions_that_measure_them() -> None:
    measured = yaml.safe_load((Path(__file__).parent / "fixtures" / "body_questions.yaml").read_text(encoding="utf-8"))
    asked = {q["text"] for part in measured.values() for q in part}
    assert not asked & {text for group in QUESTIONS for text in group}
    assert len(asked) == 194
