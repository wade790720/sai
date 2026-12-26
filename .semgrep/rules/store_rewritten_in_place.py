"""Examples for store_rewritten_in_place.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file."""

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml


def trim_in_place(log: Path) -> None:
    lines = log.read_text(encoding="utf-8").splitlines()[-100:]
    # ruleid: store-rewritten-in-place
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_bundle_in_place(paths: dict[str, Path], bundle: dict[str, Any]) -> None:
    path = paths.get(bundle["id"])
    if path is None:
        return
    # ruleid: store-rewritten-in-place
    path.write_text(yaml.safe_dump(bundle, allow_unicode=True), encoding="utf-8")


def trim_through_a_temporary_file(log: Path) -> None:
    lines = log.read_text(encoding="utf-8").splitlines()[-100:]
    tmp = log.with_name(log.name + ".tmp")
    # ok: store-rewritten-in-place
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, log)


def write_bundle_through_a_temporary_file(path: Path, bundle: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        # ok: store-rewritten-in-place
        tmp.write_text(yaml.safe_dump(bundle, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def change_the_temporary_file_first(path: Path, more: str) -> None:
    tmp = path.with_suffix(".tmp")
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + more, encoding="utf-8")
    os.replace(tmp, path)


def publish_in_other_ways(tmp: Path, path: Path, publish: Callable[[Path, Path], None]) -> None:
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + "a", encoding="utf-8")
    tmp.rename(path)
    # ok: store-rewritten-in-place
    tmp.write_text(text + "b", encoding="utf-8")
    shutil.move(tmp, path)
    # ok: store-rewritten-in-place
    tmp.write_text(text + "c", encoding="utf-8")
    publish(tmp, path)


def write_a_new_export(folder: Path, bundle: dict[str, Any]) -> None:
    # ok: store-rewritten-in-place
    (folder / "export.yaml").write_text(yaml.safe_dump(bundle), encoding="utf-8")
