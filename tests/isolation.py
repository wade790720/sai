"""Test isolation guard (TEST-ISOLATION-001 is open; used by RUNTIME-CHAT-003C).

`isolated_core()` builds a SaiCore whose writable stores all live under the
test's tmp_path, swaps the vision routes for a fake provider (a real key would
otherwise send test images to a real company), and `assert_isolated()` fails
fast if any persisting store, or the Knowledge root (promote_bundle writes
there even when the store itself does not persist), resolves inside the
person's REAL data (tests/sandbox.py real_roots: canonical paths, not string
prefixes). The suite-wide sandbox (tests/conftest.py) is the backstop; this
is the explicit check a fixture runs before it serves anything.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterator, Optional

from sai.models.base import ModelProvider
from sai.models.schema import ModelResponse
from tests.sandbox import SANDBOX, canonical, inside

_PATH_ATTRS = ("root", "_root", "persist_dir", "_persist_dir", "path", "_path", "base_dir", "dir",
               "db_path", "jsonl_path", "_snapshot_root", "_dir")


class IsolationError(AssertionError):
    pass


def _paths(obj: Any, seen: set[int], depth: int = 0) -> Iterator[tuple[str, Path, bool]]:
    if depth > 2 or id(obj) in seen or obj is None or isinstance(obj, (str, bytes, int, float, bool, Path)):
        return
    seen.add(id(obj))
    persists = bool(getattr(obj, "persist", True))
    for attr in _PATH_ATTRS:
        try:
            value = object.__getattribute__(obj, attr) if attr.startswith("_") else getattr(obj, attr, None)
        except (AttributeError, TypeError):
            value = None
        if isinstance(value, (str, Path)) and str(value):
            yield f"{type(obj).__name__}.{attr}", Path(value), persists
    for name, value in list(getattr(obj, "__dict__", {}).items()):
        if not name.startswith("__") and hasattr(value, "__dict__"):
            yield from _paths(value, seen, depth + 1)


def assert_isolated(core: Any, tmp_path: Path) -> None:
    protected = SANDBOX.protected
    bad = []
    for where, path, persists in _paths(core, set()):
        c = canonical(path)
        knowledge_root = where.startswith("WorkspaceKnowledgeStore")
        if any(inside(c, root) for root in protected) and (persists or knowledge_root):
            bad.append(where)
    if bad:
        raise IsolationError("store(s) point at the real data directory: " + "; ".join(sorted(set(bad))))
    if not inside(canonical(core.knowledge.root), canonical(tmp_path)):
        raise IsolationError("Knowledge root must be inside the test's tmp dir")


class FakeVision(ModelProvider):
    """A vision-capable adapter that records exactly what it was sent."""

    supports_images = True

    def __init__(self, name: str = "fakevis", reply: Optional[dict] = None, fail: Optional[str] = None,
                 configured: bool = True) -> None:
        self.name = name
        self.model = "see-1"
        self.base_url = f"https://{name}.vision.example/v1"
        self.reply = reply if reply is not None else {"image_kind": "screenshot", "visible_text": "範例文字 42",
                                                      "description": "A white page with one line of text.",
                                                      "uncertain": ""}
        self.fail = fail
        self._configured = configured
        self.calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return self._configured

    def configured(self) -> bool:
        return self._configured

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        model = kwargs.get("model") or self.model
        self.calls.append(
            {
                "prompt": prompt,
                "images": kwargs.get("images") or [],
                "model": model,
                "max_tokens": kwargs.get("max_tokens"),
            }
        )
        if self.fail:
            return ModelResponse(text="", provider=self.name, model=model, status="error", error="refused",
                                 error_code=self.fail, latency_ms=5)
        return ModelResponse(text=json.dumps(self.reply, ensure_ascii=False), provider=self.name, model=model,
                             latency_ms=12, usage={"total_tokens": 50})


def use_vision(core: Any, *providers: FakeVision, allow_fallback: bool = False) -> None:
    """Point the core's vision routes at fake providers only."""
    cfg = copy.deepcopy(core.router.config)
    cfg.setdefault("providers", {})
    for other in cfg["providers"].values():
        other.pop("vision_models", None)
    for p in providers:
        core.router.providers[p.name] = p
        cfg["providers"][p.name] = {"type": "fake", "enabled": True, "vision_models": [p.model]}
    cfg["vision"] = {"enabled": True, "allow_fallback": allow_fallback}
    core.router.config = cfg
    if core.attachments.vision is None:
        from sai.attachments.vision import VisionExtractor

        core.attachments.vision = VisionExtractor(core.router)


def isolated_core(tmp_path: Path, *, vision: Optional[FakeVision] = None, **kwargs: Any):
    from sai.attachments import AttachmentService
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True,
                   knowledge=WorkspaceKnowledgeStore(persist_dir=tmp_path / "workspace"),
                   attachments=AttachmentService(root=tmp_path / "att"), **kwargs)
    use_vision(core, vision or FakeVision())
    assert_isolated(core, tmp_path)
    return core


def drop_server_core() -> None:
    """Stop the server's shared SaiCore and forget it, so the next request builds one under this test's SAI_ROOT."""
    from sai.runtime import server as srv

    with srv._CORE_LOCK:
        if srv._CORE is not None:
            srv._CORE.workers.stop()
        srv._CORE = None
