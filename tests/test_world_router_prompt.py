"""build_routing_prompt keeps its 4,000-character bound without handing the model half a label."""

from sai.runtime.world_router import MAX_INPUT_CHARS, build_routing_prompt

LABELS = [f"領域標籤{i:02d}很長很長的名字" for i in range(20)]


def _label_lines(prompt: str) -> list[str]:
    return [line[2:] for line in prompt.splitlines() if line.startswith("- ")]


def test_short_turn_keeps_every_hint():
    prompt = build_routing_prompt("我在做品牌設計", "好的", existing_domain_labels=LABELS)
    assert _label_lines(prompt) == LABELS


def test_tight_budget_drops_whole_hint_lines_never_half_a_label():
    for size in range(MAX_INPUT_CHARS - 400, MAX_INPUT_CHARS, 7):
        prompt = build_routing_prompt(
            "我" * size, "好", existing_self_titles=LABELS, existing_domain_labels=LABELS
        )
        assert len(prompt) <= MAX_INPUT_CHARS
        assert set(_label_lines(prompt)) <= set(LABELS), size


def test_long_turn_is_cut_to_the_bound_user_text_first():
    prompt = build_routing_prompt("我" * 5000, "答" * 100, existing_domain_labels=LABELS)
    assert len(prompt) == MAX_INPUT_CHARS and prompt.endswith(" END>>>")
    assert "答" not in prompt and _label_lines(prompt) == []
