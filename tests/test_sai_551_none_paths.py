"""A value mypy reported as possibly None that is None at run time."""

from __future__ import annotations

from sai.runtime.publisher import publisher_domain
from sai.runtime.research import independence_group


def test_a_link_without_a_host_has_no_publisher() -> None:
    assert publisher_domain("http:///page") == ""
    assert independence_group({"read_now": True, "url": "file:///notes.txt"}) == "web:"


