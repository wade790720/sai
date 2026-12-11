"""Skills: a draft from a confirmed Pattern, import, create and trial.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sai.runtime import skills as skills_mod
from sai.runtime.skills import SkillError
from sai.vocabulary import CONFIRMED_STATUS

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class SkillService:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _confirmed_pattern(self, pattern_id: Any) -> Any:
        rec = self.core.memory.get(pattern_id) if isinstance(pattern_id, str) else None
        if rec is None or rec.kind != "PATTERN" or not self.core._owns(rec.workspace_id):
            raise SkillError("pattern_not_found", 404)
        if rec.status != CONFIRMED_STATUS:
            raise SkillError("pattern_not_confirmed", 409)
        return rec

    def skill_draft(self, pattern_id: Any) -> dict[str, Any]:
        """A SKILL.md draft from a CONFIRMED Pattern and its Cases; writes nothing, no model call."""
        pattern = self._confirmed_pattern(pattern_id)
        cases = [
            c
            for c in (self.core.memory.get(i) for i in (pattern.metadata or {}).get("evidence_case_ids") or [])
            if c is not None and c.kind == "CASE" and self.core._owns(c.workspace_id)
        ]
        return {
            "skill_md": skills_mod.draft_from_pattern(pattern, cases),
            "source": {"kind": "GROWN", "pattern_id": pattern.id},
        }

    def skill_import(self, data: dict[str, Any]) -> Any:
        import base64
        import binascii

        raw = data.get("zip_base64")
        if not isinstance(raw, str) or not raw:
            raise SkillError("zip_base64_required")
        if len(raw) > skills_mod.MAX_PACKAGE_BYTES * 4 // 3 + 8:
            raise SkillError("package_too_large", 413)
        try:
            blob = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise SkillError("invalid_base64") from None
        return self.core.skills.save(
            self.core.workspace_id, skills_mod.read_package(blob), {"kind": "INSTALLED"}, replaces=data.get("replaces")
        )

    def skill_create(self, data: dict[str, Any]) -> Any:
        source = data.get("source")
        if not isinstance(source, dict) or source.get("kind") != "GROWN":
            raise SkillError("invalid_source")
        pattern = self._confirmed_pattern(source.get("pattern_id"))
        text = data.get("skill_md")
        if not isinstance(text, str):
            raise SkillError("skill_md_must_be_text")
        return self.core.skills.save(
            self.core.workspace_id,
            {"SKILL.md": text.encode("utf-8")},
            {"kind": "GROWN", "pattern_id": pattern.id},
            replaces=data.get("replaces"),
        )

    def skill_trial(self, skill_id: str) -> list[dict[str, Any]]:
        sk = self.core.skills.get(skill_id, self.core.workspace_id)
        return skills_mod.trial_cases(
            sk, self.core.memory.list_by_kind("CASE", workspace_id=self.core.workspace_id, limit=100_000)
        )
