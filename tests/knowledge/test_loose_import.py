"""「匯入檔案」 batches (`loose_is_new`): a loose file never versions an earlier one by its bare name."""

from __future__ import annotations

from pathlib import Path

from tests.knowledge.test_source_revisions import WS, _count, _setup


def _drop(service, files, *, loose_is_new=True):
    cid = service.create(WS, "", loose_is_new=loose_is_new)["id"]
    for path, data in files.items():
        service.add_file(cid, WS, path, lambda sink, data=data: (sink(data), len(data))[1])
    return {i["original_path"]: i for i in service.inventory(cid, WS)["items"]}


def test_two_different_loose_files_with_one_name_are_two_originals(tmp_path: Path):
    library, service = _setup(tmp_path)
    a = _drop(service, {"notes.txt": b"Meeting with the bank about the loan."})["notes.txt"]
    b = _drop(service, {"notes.txt": b"Recipe: bake the bread for an hour."})["notes.txt"]
    assert "revision_of" not in b and "same_bytes_as" not in b
    assert a["independence_key"] != b["independence_key"]
    assert _count(library) == 2
    # The title the person sees is the bare name, never a batch prefix.
    assert a["title"] == b["title"] == "notes"


def test_same_bytes_in_a_later_batch_is_stored_once(tmp_path: Path):
    library, service = _setup(tmp_path)
    a = _drop(service, {"notes.txt": b"one text"})["notes.txt"]
    b = _drop(service, {"notes.txt": b"one text"})["notes.txt"]
    assert b["same_bytes_as"] == f"source.ingest.{a['run_id']}"
    assert _count(library) == 1


def test_a_folder_and_a_zip_keep_the_path_version_rule(tmp_path: Path):
    """The line: a path with a folder part, or any file from a zip, still chains by path."""
    import io
    import zipfile

    library, service = _setup(tmp_path)
    _drop(service, {"proj/page.md": b"# v1", "proj/other.md": b"# other"})
    again = _drop(service, {"proj/page.md": b"# v2 changed", "proj/other.md": b"# other"})
    assert again["proj/page.md"]["revision"] == 2
    assert again["proj/other.md"].get("same_bytes_as")

    def zipped(body: bytes) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("flat.md", body)
        return buf.getvalue()

    _drop(service, {"a.zip": zipped(b"# zip v1")})
    z2 = _drop(service, {"a.zip": zipped(b"# zip v2")})
    assert z2["flat.md"]["revision"] == 2


def test_without_the_flag_a_loose_file_still_chains(tmp_path: Path):
    _library, service = _setup(tmp_path)
    _drop(service, {"notes.txt": b"first"}, loose_is_new=False)
    b = _drop(service, {"notes.txt": b"second"}, loose_is_new=False)["notes.txt"]
    assert b["revision"] == 2
