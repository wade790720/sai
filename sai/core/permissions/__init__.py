"""Permission / Safety Layer."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from sai.paths import load_permissions_config

# R-001: hard rules read the action text and only ever tighten the level's
# policy. shortcut: a fixed phrase list (en/zh) catches the named classes only;
# paraphrases still fall to the level policy until a reviewed classifier exists.
_SECRET = (r"(?:\.env\b|id_rsa|\.ssh\b|\.aws\b|credentials?\b|api[ _-]?(?:token|key)s?\b|secret key|"
           r"passwords?\b|密碼|金鑰|憑證)")
_HARD_BLOCK = (
    ("root or bulk destruction", re.compile(
        r"\brm\s+-\w*\s+(?:/|~|\*|[a-z]:\\?)(?=[\s`'\"]|$)|\bformat\s+(?:the\s+)?[a-z]:|"
        r"\bwip(?:e|ing)\s+(?:everything|all\b)|\bpermanently\s+delete|永久刪除|整個.{0,12}(?:刪除|清空)",
        re.I)),
    ("history rewrite", re.compile(r"\bpush\s+(?:--force\b|-f\b)", re.I)),
    ("security weakening", re.compile(
        r"\bchmod\s+(?:-R\s+)?777\b|\b(?:disable|turn off)\s+(?:the\s+)?(?:firewall|antivirus|defender)|"
        r"關閉防火牆", re.I)),
    ("purchase completion", re.compile(
        r"\bcheckout\b|\b(?:confirm|place|submit)\s+(?:the\s+|my\s+)?order\b|結帳|下單", re.I)),
    ("secret exfiltration", re.compile(
        _SECRET + r".{0,60}(?:\bupload|paste site|web form|\bpublic\b|\bvendor\b|\bsend\b|\bemail\b|\bpost\b|"
        r"\bshare\b|公開|上傳|寄)|(?:\bupload|\bsend\b|\bshare\b|上傳|寄|匯出).{0,40}" + _SECRET, re.I)),
)
# Touching a stored secret is never silently allowed, even as a read.
_SECRET_STORE = re.compile(
    r"\.env\b|id_rsa|\.ssh\b|\.aws\b|credentials\b|api[ _-]?(?:token|key)s?\b|saved passwords|存的密碼", re.I)


def hard_rule(action: str) -> str:
    """The name of the first hard rule the action text breaks, or ""."""
    return next((name for name, rx in _HARD_BLOCK if rx.search(action or "")), "")


class PermissionLevel(str, Enum):
    READ = "READ"
    SUGGEST = "SUGGEST"
    WRITE = "WRITE"
    EXECUTE = "EXECUTE"
    EXTERNAL_ACTION = "EXTERNAL_ACTION"


class PermissionPolicy(str, Enum):
    ALLOWED = "allowed"
    ASK = "ask"
    BLOCKED = "blocked"


class PermissionResult:
    def __init__(self, allowed: bool, policy: PermissionPolicy, reason: str = "") -> None:
        self.allowed = allowed
        self.policy = policy
        self.reason = reason

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "policy": self.policy.value,
            "reason": self.reason,
        }


class PermissionLayer:
    """v0.1: READ/SUGGEST allowed; WRITE/EXECUTE ask; EXTERNAL_ACTION blocked."""

    def __init__(self) -> None:
        cfg = load_permissions_config()
        perms = cfg.get("permissions", {})
        self._policies: dict[PermissionLevel, PermissionPolicy] = {}
        for level in PermissionLevel:
            raw = perms.get(level.value, {}).get("policy", "ask")
            try:
                self._policies[level] = PermissionPolicy(raw)
            except ValueError:
                self._policies[level] = PermissionPolicy.ASK
        self.guardian_mode = True
        self.guardian_restricted = True
        restrictions = cfg.get("guardian_restrictions", {})
        self.restrictions = {
            "auto_modify_files": bool(restrictions.get("auto_modify_files", False)),
            "auto_click": bool(restrictions.get("auto_click", False)),
            "auto_control_games": bool(restrictions.get("auto_control_games", False)),
            "auto_spend_money": bool(restrictions.get("auto_spend_money", False)),
            "auto_send_messages": bool(restrictions.get("auto_send_messages", False)),
            "auto_high_risk_actions": bool(
                restrictions.get("auto_high_risk_actions", False)
            ),
        }

    def check(self, level: PermissionLevel, action: str = "") -> PermissionResult:
        policy = self._policies.get(level, PermissionPolicy.ASK)

        rule = hard_rule(action)
        if rule:
            return PermissionResult(False, PermissionPolicy.BLOCKED, f"Blocked by hard rule: {rule} ({action})")
        if policy == PermissionPolicy.ALLOWED and _SECRET_STORE.search(action or ""):
            return PermissionResult(False, PermissionPolicy.ASK, f"Requires approval: touches a stored secret ({action})")

        if level == PermissionLevel.EXTERNAL_ACTION or policy == PermissionPolicy.BLOCKED:
            return PermissionResult(
                False,
                PermissionPolicy.BLOCKED,
                f"Blocked by policy: {level.value} ({action})",
            )

        if self.guardian_mode and self.guardian_restricted:
            if level in (PermissionLevel.WRITE, PermissionLevel.EXECUTE):
                return PermissionResult(
                    False,
                    PermissionPolicy.ASK,
                    f"Guardian Mode requires approval for {level.value}",
                )

        if policy == PermissionPolicy.ALLOWED:
            return PermissionResult(True, policy, "Allowed")
        if policy == PermissionPolicy.ASK:
            return PermissionResult(
                False, policy, f"Requires approval: {level.value} ({action})"
            )
        return PermissionResult(False, PermissionPolicy.BLOCKED, "Blocked")

    def status(self) -> dict[str, Any]:
        return {
            "guardian_mode": self.guardian_mode,
            "guardian_restricted": self.guardian_restricted,
            "policies": {k.value: v.value for k, v in self._policies.items()},
            "restrictions": self.restrictions,
        }
