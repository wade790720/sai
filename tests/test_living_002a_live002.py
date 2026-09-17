"""LIVING-002A-LIVE-002 — table fidelity, explicit child pages, UTF-8.

Found by importing a real page (「濃縮EMBA學習記錄」). Two gaps that only a
real document exposes: its tables came through as `[unsupported block: table]`,
and its ten child pages came through as bare references with no way to bring
them in.

Fake transport only. No network, no real token, no writes to real user data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from sai.connectors.notion.adapter import NotionAdapter
from sai.connectors.notion.normalize import (
    blocks_to_text,
    cell_to_text,
    collect_unsupported,
    table_to_lines,
)
from test_living_002a import FAKE_TOKEN, PAGE_ID, FakeNotion, block, notion_page, rt


# =====================================================================
# helpers
# =====================================================================


def pid(label: str) -> str:
    """A realistic Notion page id. `parse_page_ref` requires 32 hex, and a
    fixture using CHILD_1 would test the parser instead of the traversal."""
    digest = f"{abs(hash(label)) :032x}"[-32:]
    return f"{digest[0:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


CHILD_1 = "aaaa1111-2222-3333-4444-555566667777"
CHILD_2 = "bbbb1111-2222-3333-4444-555566667777"
GRAND_1 = "cccc1111-2222-3333-4444-555566667777"
SHARED = "dddd1111-2222-3333-4444-555566667777"
UNRELATED = "eeee1111-2222-3333-4444-555566667777"
BAD = "ffff1111-2222-3333-4444-555566667777"
OK1 = "a1b2c3d4-0000-0000-0000-000000000001"
OK2 = "a1b2c3d4-0000-0000-0000-000000000002"
GONE = "a1b2c3d4-0000-0000-0000-000000000003"
L1 = "a1b2c3d4-0000-0000-0000-00000000000a"
L2 = "a1b2c3d4-0000-0000-0000-00000000000b"
L3 = "a1b2c3d4-0000-0000-0000-00000000000c"
A_PAGE = "a1b2c3d4-0000-0000-0000-0000000000a1"
B_PAGE = "a1b2c3d4-0000-0000-0000-0000000000b1"
MINE = "a1b2c3d4-0000-0000-0000-0000000000c1"


def kid(index: int) -> str:
    return f"a1b2c3d4-0000-0000-0000-0000000000{index:02d}"


def row(*cells: str, id: str = "row") -> dict[str, Any]:
    return {
        "object": "block",
        "id": id,
        "type": "table_row",
        "has_children": False,
        "table_row": {"cells": [rt(c) if c else [] for c in cells]},
    }


def table(
    *rows: dict[str, Any],
    id: str = "tbl",
    has_column_header: bool = True,
    has_row_header: bool = False,
) -> dict[str, Any]:
    width = max((len(r["table_row"]["cells"]) for r in rows), default=0)
    return {
        "object": "block",
        "id": id,
        "type": "table",
        "has_children": True,
        "table": {
            "table_width": width,
            "has_column_header": has_column_header,
            "has_row_header": has_row_header,
        },
        "_children": list(rows),
    }


def register_table(
    fake: FakeNotion,
    *rows: dict[str, Any],
    block_id: str = "tbl",
    has_column_header: bool = True,
) -> dict[str, Any]:
    """A table block whose rows the FAKE serves, the way Notion really does.

    `/blocks/<table_id>/children` is where table_row lives; a fixture that
    pre-fills `_children` would be overwritten by the adapter's own fetch and
    would quietly test nothing.
    """
    fake.set_children(block_id, list(rows))
    return {
        "object": "block",
        "id": block_id,
        "type": "table",
        "has_children": True,
        "table": {
            "table_width": max((len(r["table_row"]["cells"]) for r in rows), default=0),
            "has_column_header": has_column_header,
            "has_row_header": False,
        },
    }


def child_page(page_id: str, title: str) -> dict[str, Any]:
    """A Notion child_page block — its own id IS the page it points at."""
    return {
        "object": "block",
        "id": page_id,
        "type": "child_page",
        "has_children": True,
        "child_page": {"title": title},
    }


@pytest.fixture()
def fake() -> FakeNotion:
    return FakeNotion()


@pytest.fixture()
def adapter(fake: FakeNotion, tmp_path: Path) -> NotionAdapter:
    return NotionAdapter(
        fake.client(), cache_dir=tmp_path / "cache", staging_root=tmp_path / "staging"
    )


class MultiPageNotion(FakeNotion):
    """Serves several pages, so a tree can actually be walked."""

    def __init__(self) -> None:
        super().__init__()
        self.pages: dict[str, dict[str, Any]] = {}
        self.failing: dict[str, int] = {}
        self.fetched_page_ids: list[str] = []

    def add_page(self, page_id: str, title: str, children: list[dict[str, Any]]) -> None:
        self.pages[page_id] = notion_page(
            id=page_id,
            url=f"https://app.notion.com/p/wadezhu/{title}-{page_id.replace('-', '')}",
            properties={"名稱": {"type": "title", "title": rt(title)}},
        )
        self.set_children(page_id, children)

    def fail_page(self, page_id: str, status: int = 403) -> None:
        self.failing[page_id] = status

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/v1/pages/"):
            page_id = path[len("/v1/pages/") :]
            self.requests.append(request)
            self.fetched_page_ids.append(page_id)
            if page_id in self.failing:
                return httpx.Response(
                    self.failing[page_id], json={"code": "restricted_resource", "message": "no"}
                )
            page = self.pages.get(page_id)
            if page is None:
                return httpx.Response(404, json={"code": "object_not_found", "message": GONE})
            return httpx.Response(200, json=page)
        return super()._handle(request)


def tree_adapter(fake: MultiPageNotion, tmp_path: Path, **kwargs: Any) -> NotionAdapter:
    return NotionAdapter(
        fake.client(), cache_dir=tmp_path / "cache", staging_root=tmp_path / "staging", **kwargs
    )


# =====================================================================
# A. TABLES
# =====================================================================


def test_a_the_exact_table_from_the_live_page() -> None:
    """The shape that came through as [unsupported block: table]."""
    rendered = blocks_to_text(
        [
            table(
                row("戰略設計", "世界級標準", id="r1"),
                row("價值創造", "獨一無二的心錨", id="r2"),
                row("產品戰略", "聚焦品牌第一", id="r3"),
            )
        ]
    )
    assert rendered == (
        "| 戰略設計 | 世界級標準 |\n"
        "| --- | --- |\n"
        "| 價值創造 | 獨一無二的心錨 |\n"
        "| 產品戰略 | 聚焦品牌第一 |"
    )


def test_b_tables_are_no_longer_unsupported() -> None:
    blocks = [table(row("a", "b"), row("c", "d"))]
    rendered = blocks_to_text(blocks)
    assert "[unsupported block: table]" not in rendered
    assert "[unsupported block: table_row]" not in rendered
    assert collect_unsupported(blocks) == []


def test_c_rows_are_not_rendered_twice() -> None:
    """The table draws its own rows, so the generic child walk must not also
    emit them as loose text underneath."""
    rendered = blocks_to_text([table(row("戰略設計", "世界級標準"))])
    assert rendered.count("戰略設計") == 1


def test_d_without_a_column_header_no_row_is_promoted() -> None:
    """Markdown needs a delimiter row. Using row 1 as the header would assert
    a structure Notion explicitly says the table does not have."""
    rendered = blocks_to_text(
        [table(row("價值創造", "心錨"), row("產品戰略", "聚焦"), has_column_header=False)]
    )
    lines = rendered.splitlines()
    assert lines[0] == "|  |  |"
    assert lines[1] == "| --- | --- |"
    assert "| 價值創造 | 心錨 |" in lines
    assert "| 產品戰略 | 聚焦 |" in lines


def test_e_a_row_header_does_not_corrupt_the_content() -> None:
    """Markdown cannot express a row header, and inventing bold syntax for it
    would put formatting into the text as if it were meaning."""
    rendered = blocks_to_text(
        [table(row("項目", "說明"), row("戰略設計", "世界級標準"), has_row_header=True)]
    )
    assert "| 戰略設計 | 世界級標準 |" in rendered
    assert "**" not in rendered


def test_f_empty_cells_survive() -> None:
    rendered = blocks_to_text([table(row("項目", "說明"), row("戰略設計", ""))])
    assert "| 戰略設計 |  |" in rendered


def test_g_a_pipe_in_a_cell_cannot_shift_the_columns() -> None:
    """An unescaped pipe ends the column early and moves every later value
    under the wrong header."""
    assert cell_to_text(rt("A|B")) == "A\\|B"
    rendered = blocks_to_text([table(row("h1", "h2"), row("A|B", "C"))])
    row_line = [line for line in rendered.splitlines() if "A" in line and "C" in line][0]
    assert row_line == "| A\\|B | C |"
    assert row_line.count("|") - row_line.count("\\|") == 3


def test_h_a_newline_in_a_cell_does_not_end_the_row() -> None:
    assert cell_to_text(rt("line one\nline two")) == "line one line two"
    assert "<br>" not in cell_to_text(rt("a\nb"))


def test_i_an_uneven_row_loses_nothing() -> None:
    """Markdown convention is to ignore surplus cells. An importer that drops
    content silently is the one thing this connector must never be."""
    rendered = blocks_to_text(
        [table(row("h1", "h2"), row("a", "b", "SURPLUS"), row("short"))]
    )
    assert "SURPLUS" in rendered
    assert "short" in rendered
    for line in rendered.splitlines():
        assert line.count("|") - line.count("\\|") == 4, line


@pytest.mark.parametrize(
    "broken",
    [
        {"type": "table", "id": "t", "table": {}, "_children": []},
        {"type": "table", "id": "t", "table": {"has_column_header": True}},
        {"type": "table", "id": "t", "table": None, "_children": [{"type": "table_row"}]},
        {"type": "table", "id": "t", "_children": [{"type": "table_row", "table_row": {}}]},
        {"type": "table", "id": "t", "_children": "not a list"},
    ],
)
def test_j_a_malformed_table_does_not_crash(broken: dict[str, Any]) -> None:
    assert isinstance(table_to_lines(broken), list)
    assert isinstance(blocks_to_text([broken]), str)


def test_k_a_detached_row_still_renders() -> None:
    """A table_row outside a table is still the page's words."""
    rendered = blocks_to_text([row("戰略設計", "世界級標準", id="orphan")])
    assert "戰略設計" in rendered
    assert "unsupported" not in rendered


def test_l_a_table_reaches_the_materialized_file(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    fake.set_children(
        PAGE_ID,
        [
            block("heading_2", id="h", rich_text=rt("核心觀念")),
            register_table(
                fake,
                row("戰略設計", "世界級標準", id="r1"),
                row("價值創造", "獨一無二的心錨", id="r2"),
            ),
        ],
    )
    result = adapter.import_page(PAGE_ID)
    text = result.content_path.read_text(encoding="utf-8")
    assert "| 戰略設計 | 世界級標準 |" in text
    assert "| 價值創造 | 獨一無二的心錨 |" in text
    assert "unsupported" not in text
    assert result.fetched.unsupported_types == []


# =====================================================================
# B. CHILD PAGES — default stays safe
# =====================================================================


def test_m_default_import_does_not_fetch_child_pages(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Parent", [child_page(CHILD_1, "EMBA_0617am-1")])
    fake.add_page(CHILD_1, "EMBA_0617am-1", [block("paragraph", id="p", rich_text=rt("HIDDEN"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID)

    assert len(report.results) == 1
    assert CHILD_1 not in fake.fetched_page_ids
    assert "HIDDEN" not in report.results[0].content_path.read_text(encoding="utf-8")
    # Still visible as a reference, and discoverable by the caller.
    assert report.results[0].fetched.child_page_ids == [CHILD_1]
    assert "[child page] EMBA_0617am-1" in report.results[0].content_path.read_text(
        encoding="utf-8"
    )


def test_n_the_flag_imports_children_as_their_own_sources(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(
        PAGE_ID,
        "濃縮EMBA學習記錄",
        [child_page(CHILD_1, "EMBA_0617am-1"), child_page(CHILD_2, "EMBA_0617am-2")],
    )
    fake.add_page(CHILD_1, "EMBA_0617am-1", [block("paragraph", id="a", rich_text=rt("第一節"))])
    fake.add_page(CHILD_2, "EMBA_0617am-2", [block("paragraph", id="b", rich_text=rt("第二節"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert len(report.results) == 3
    assert report.ok

    # Each page is its OWN source, not one flattened blob. Flattening would
    # make every retrieved excerpt cite the parent.
    external_ids = {r.envelope.external_id for r in report.results}
    assert external_ids == {PAGE_ID, CHILD_1, CHILD_2}
    assert len({r.envelope.envelope_id for r in report.results}) == 3
    assert len({r.run.run_id for r in report.results}) == 3
    assert len({r.content_path for r in report.results}) == 3

    by_id = {r.envelope.external_id: r for r in report.results}
    assert "第一節" in by_id[CHILD_1].content_path.read_text(encoding="utf-8")
    assert "第一節" not in by_id[PAGE_ID].content_path.read_text(encoding="utf-8")


def test_o_parent_and_root_provenance_is_recorded(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [child_page(GRAND_1, "Grandchild")])
    fake.add_page(GRAND_1, "Grandchild", [block("paragraph", id="g", rich_text=rt("deep"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)
    by_id = {r.envelope.external_id: r.envelope.metadata for r in report.results}

    assert by_id[PAGE_ID]["notion_parent_page_id"] is None
    assert by_id[PAGE_ID]["notion_depth"] == 0
    assert by_id[CHILD_1]["notion_parent_page_id"] == PAGE_ID
    assert by_id[CHILD_1]["notion_root_page_id"] == PAGE_ID
    assert by_id[CHILD_1]["notion_depth"] == 1
    assert by_id[GRAND_1]["notion_parent_page_id"] == CHILD_1
    assert by_id[GRAND_1]["notion_root_page_id"] == PAGE_ID
    assert by_id[GRAND_1]["notion_depth"] == 2


def test_p_lineage_metadata_did_not_widen_source_envelope() -> None:
    from sai.cognition.source import SourceEnvelope

    assert not any("notion" in f.lower() for f in SourceEnvelope.model_fields)
    assert not any("parent" in f.lower() for f in SourceEnvelope.model_fields)


# =====================================================================
# C. RECURSION SAFETY
# =====================================================================


def test_q_child_depth_is_capped_and_reported(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "L0", [child_page(L1, "L1")])
    fake.add_page(L1, "L1", [child_page(L2, "L2")])
    fake.add_page(L2, "L2", [child_page(L3, "L3")])
    fake.add_page(L3, "L3", [block("paragraph", id="x", rich_text=rt("TOO DEEP"))])

    report = tree_adapter(fake, tmp_path, max_child_depth=1).import_tree(
        PAGE_ID, include_child_pages=True
    )

    assert {r.envelope.external_id for r in report.results} == {PAGE_ID, L1}
    assert L2 not in fake.fetched_page_ids
    assert any("depth" in m for m in report.limit_reached)
    assert not report.ok, "a partial traversal is not a clean success"


def test_r_page_count_is_capped_and_reported(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(
        PAGE_ID, "Root", [child_page(kid(i), f"Child {i}") for i in range(10)]
    )
    for i in range(10):
        fake.add_page(kid(i), f"Child {i}", [block("paragraph", id="p", rich_text=rt(f"body {i}"))])

    report = tree_adapter(fake, tmp_path, max_pages=4).import_tree(
        PAGE_ID, include_child_pages=True
    )

    assert len(report.results) == 4
    assert report.skipped, "skipped pages must be named, not silently dropped"
    assert any("page limit" in m for m in report.limit_reached)
    assert not report.ok


def test_s_a_cycle_terminates(tmp_path: Path) -> None:
    """Notion allows a child page to link back at an ancestor."""
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "A", [child_page(B_PAGE, "B")])
    fake.add_page(B_PAGE, "B", [child_page(PAGE_ID, "A again")])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert len(report.results) == 2
    assert any(s["reason"].startswith("already imported") for s in report.skipped)


def test_t_the_same_child_under_two_parents_is_imported_once(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(A_PAGE, "A"), child_page(B_PAGE, "B")])
    fake.add_page(A_PAGE, "A", [child_page(SHARED, "Shared")])
    fake.add_page(B_PAGE, "B", [child_page(SHARED, "Shared")])
    fake.add_page(SHARED, "Shared", [block("paragraph", id="s", rich_text=rt("once"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    shared = [r for r in report.results if r.envelope.external_id == SHARED]
    assert len(shared) == 1, "one page, one source — not one per path to it"
    assert fake.fetched_page_ids.count(SHARED) == 1


def test_u_traversal_cannot_escape_the_selected_subtree(tmp_path: Path) -> None:
    """Containment is structural: only ids found as child_page blocks of
    already-visited pages are ever enqueued. There is no search call."""
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Chosen root", [child_page(MINE, "Mine")])
    fake.add_page(MINE, "Mine", [block("paragraph", id="p", rich_text=rt("ok"))])
    fake.add_page(UNRELATED, "Someone else's page", [block("paragraph", id="x", rich_text=rt("NO"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert UNRELATED not in fake.fetched_page_ids
    assert all("/v1/search" not in str(r.url) for r in fake.requests)
    assert {r.envelope.external_id for r in report.results} == {PAGE_ID, MINE}


# =====================================================================
# F. FAILURE ISOLATION
# =====================================================================


def test_v_one_failed_child_does_not_discard_its_siblings(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(
        PAGE_ID, "Root", [child_page(OK1, "OK 1"), child_page(BAD, "Bad"), child_page(OK2, "OK 2")]
    )
    fake.add_page(OK1, "OK 1", [block("paragraph", id="a", rich_text=rt("first"))])
    fake.add_page(OK2, "OK 2", [block("paragraph", id="b", rich_text=rt("second"))])
    fake.fail_page(BAD, 403)

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert {r.envelope.external_id for r in report.results} == {PAGE_ID, OK1, OK2}
    assert len(report.failures) == 1
    assert report.failures[0]["page_id"] == BAD
    assert report.failures[0]["code"] == "forbidden"
    assert "shared with the integration" in report.failures[0]["hint"]


def test_w_a_partial_import_is_never_reported_as_success(tmp_path: Path) -> None:
    """Calling this SUCCESS would have someone activate a bundle believing it
    holds material it does not."""
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(GONE, "Deleted")])
    fake.fail_page(GONE, 404)

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert not report.ok
    summary = report.summary()
    assert summary["failed"] == 1
    assert summary["imported"] == 1
    assert summary["failures"][0]["code"] == "not_found"


def test_x_the_summary_names_every_outcome_bucket(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [block("paragraph", id="p", rich_text=rt("body"))])
    summary = tree_adapter(fake, tmp_path).import_tree(PAGE_ID).summary()
    for key in ("imported", "unchanged", "failed", "skipped", "limit_reached"):
        assert key in summary, key


# =====================================================================
# E. RE-IMPORT
# =====================================================================


def test_y_a_child_keeps_its_identity_across_repeated_parent_imports(
    tmp_path: Path,
) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [block("paragraph", id="c", rich_text=rt("stable"))])
    adapter = tree_adapter(fake, tmp_path)

    first = adapter.import_tree(PAGE_ID, include_child_pages=True)
    second = adapter.import_tree(PAGE_ID, include_child_pages=True)

    f_child = {r.envelope.external_id: r for r in first.results}[CHILD_1]
    s_child = {r.envelope.external_id: r for r in second.results}[CHILD_1]

    assert f_child.envelope.envelope_id == s_child.envelope.envelope_id
    assert f_child.envelope.external_ref() == s_child.envelope.external_ref() == f"notion:{CHILD_1}"
    assert s_child.unchanged
    assert s_child.run is None, "unchanged content stages nothing"
    assert s_child.reimport_of == f_child.run.run_id
    assert second.summary()["unchanged"] == 2


def test_z_a_child_imported_alone_matches_the_one_from_the_tree(tmp_path: Path) -> None:
    """Importing a child directly must not open a second lineage for it."""
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [block("paragraph", id="c", rich_text=rt("same"))])
    adapter = tree_adapter(fake, tmp_path)

    tree = adapter.import_tree(PAGE_ID, include_child_pages=True)
    direct = adapter.import_page(CHILD_1)

    from_tree = {r.envelope.external_id: r for r in tree.results}[CHILD_1]
    assert direct.envelope.envelope_id == from_tree.envelope.envelope_id
    assert direct.unchanged


# =====================================================================
# G. UTF-8
# =====================================================================


CJK = "濃縮EMBA學習記錄：戰略設計｜世界級標準　—　獨一無二的心錨"


def test_aa_materialized_files_are_utf8_without_a_bom(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    """The live mojibake was a PowerShell display problem, not corruption.

    Asserted on the BYTES, because reading the file back with the same codec
    used to write it would pass even if the content were wrong.
    """
    fake.page = notion_page(properties={"名稱": {"type": "title", "title": rt(CJK)}})
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt(CJK))])
    result = adapter.import_page(PAGE_ID)

    raw = result.content_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "no BOM — PowerShell's default is not our contract"
    assert raw.decode("utf-8") == result.content_path.read_text(encoding="utf-8")
    assert CJK.encode("utf-8") in raw
    # The classic mojibake signature: UTF-8 bytes read back as cp950/latin-1.
    assert "æ¿ƒ" not in raw.decode("utf-8")


def test_ab_the_round_trip_is_exact(adapter: NotionAdapter, fake: FakeNotion) -> None:
    fake.page = notion_page(properties={"名稱": {"type": "title", "title": rt(CJK)}})
    fake.set_children(
        PAGE_ID,
        [
            block("paragraph", id="p", rich_text=rt(CJK)),
            register_table(
                fake,
                row("戰略設計", "世界級標準", id="r1"),
                row("價值創造", "獨一無二的心錨", id="r2"),
            ),
        ],
    )
    result = adapter.import_page(PAGE_ID)

    assert result.envelope.title == CJK
    on_disk = result.content_path.read_text(encoding="utf-8")
    assert CJK in on_disk
    assert "| 戰略設計 | 世界級標準 |" in on_disk

    # And it survives the whole staging pipeline, not just the cache file.
    staged = Path(result.run.artifact_dir) / "normalized.txt"
    assert CJK.split("：")[0] in staged.read_text(encoding="utf-8")

    bundle_json = json.dumps(result.envelope.model_dump(mode="json"), ensure_ascii=False)
    assert CJK in bundle_json


def test_ac_child_page_files_are_utf8_too(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "根", [child_page(CHILD_1, "子頁面")])
    fake.add_page(CHILD_1, "子頁面", [block("paragraph", id="c", rich_text=rt("獨一無二的心錨"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)
    for result in report.results:
        raw = result.content_path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        raw.decode("utf-8")  # raises if it is not valid UTF-8
    child = {r.envelope.external_id: r for r in report.results}[CHILD_1]
    assert "獨一無二的心錨" in child.content_path.read_text(encoding="utf-8")


# =====================================================================
# H. STILL NO KNOWLEDGE GROWTH
# =====================================================================


def test_ad_a_tree_import_creates_no_knowledge_candidates(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [block("paragraph", id="c", rich_text=rt("body"))])

    tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    assert not (tmp_path / "cognition").exists()
    import sai.connectors.notion.adapter as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    for banned in ("propose_concept", "propose_relation", "record_growth", "CognitivePlane"):
        assert banned not in source


def test_ae_a_tree_import_never_activates(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [block("paragraph", id="c", rich_text=rt("body"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    for result in report.results:
        assert result.run.staging_scope.kind.value == "staging"
    assert not (tmp_path / "knowledge" / "workspace").exists()


def test_af_the_token_never_reaches_a_child_page_artifact(tmp_path: Path) -> None:
    fake = MultiPageNotion()
    fake.add_page(PAGE_ID, "Root", [child_page(CHILD_1, "Child")])
    fake.add_page(CHILD_1, "Child", [block("paragraph", id="c", rich_text=rt("body"))])

    report = tree_adapter(fake, tmp_path).import_tree(PAGE_ID, include_child_pages=True)

    for result in report.results:
        assert FAKE_TOKEN not in result.content_path.read_text(encoding="utf-8")
        for file in Path(result.run.artifact_dir).rglob("*"):
            if file.is_file():
                assert FAKE_TOKEN not in file.read_text(encoding="utf-8", errors="ignore")
    assert FAKE_TOKEN not in json.dumps(report.summary(), ensure_ascii=False, default=str)
