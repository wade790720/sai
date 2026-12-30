"""Examples for store_rewritten_in_place.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file."""

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from sai.attachments.store import replace_when_free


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


def publish_by_renaming(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + "a", encoding="utf-8")
    tmp.rename(path)


def publish_by_moving(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + "b", encoding="utf-8")
    shutil.move(tmp, path)


def publish_through_the_helper(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + "c", encoding="utf-8")
    replace_when_free(tmp, path)


def publish_with_named_arguments(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    # ok: store-rewritten-in-place
    tmp.write_text(text + "d", encoding="utf-8")
    os.replace(src=tmp, dst=path)


def publish_after_the_try(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    try:
        # ok: store-rewritten-in-place
        tmp.write_text(text + "e", encoding="utf-8")
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, path)


def publish_after_a_named_error(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    try:
        # ok: store-rewritten-in-place
        tmp.write_text(text + "f", encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("disk full") from exc
    tmp.replace(path)


def publish_after_the_finally(tmp: Path, path: Path, release: Callable[[], None]) -> None:
    text = tmp.read_text(encoding="utf-8")
    try:
        # ok: store-rewritten-in-place
        tmp.write_text(text + "g", encoding="utf-8")
    finally:
        release()
    os.replace(tmp, path)


def publish_in_the_else(tmp: Path, path: Path) -> None:
    text = tmp.read_text(encoding="utf-8")
    try:
        # ok: store-rewritten-in-place
        tmp.write_text(text + "h", encoding="utf-8")
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    else:
        os.replace(tmp, path)


def publish_after_the_with(tmp: Path, path: Path, lock: Any) -> None:
    text = tmp.read_text(encoding="utf-8")
    with lock:
        # ok: store-rewritten-in-place
        tmp.write_text(text + "i", encoding="utf-8")
    os.replace(tmp, path)


def publish_after_a_named_with(tmp: Path, path: Path, opened: Any) -> None:
    text = tmp.read_text(encoding="utf-8")
    with opened as handle:
        # ok: store-rewritten-in-place
        tmp.write_text(text + str(handle), encoding="utf-8")
    os.replace(tmp, path)


def trim_in_place_then_set_the_mode(log: Path) -> None:
    lines = log.read_text(encoding="utf-8").splitlines()[-100:]
    # ruleid: store-rewritten-in-place
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(log, 0o600)


def trim_in_place_then_reload(log: Path, reload: Callable[[Path], None]) -> None:
    lines = log.read_text(encoding="utf-8").splitlines()[-100:]
    # ruleid: store-rewritten-in-place
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    reload(log)


def trim_in_place_inside_a_try(log: Path) -> None:
    lines = log.read_text(encoding="utf-8").splitlines()[-100:]
    try:
        # ruleid: store-rewritten-in-place
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        os.remove(log)
        raise
    os.chmod(log, 0o600)


def write_a_new_export(folder: Path, bundle: dict[str, Any]) -> None:
    # ok: store-rewritten-in-place
    (folder / "export.yaml").write_text(yaml.safe_dump(bundle), encoding="utf-8")
