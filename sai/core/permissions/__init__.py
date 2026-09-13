"""Permission / Safety Layer."""

from __future__ import annotations

from enum import Enum
from typing import Any

from sai.paths import load_permissions_config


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
