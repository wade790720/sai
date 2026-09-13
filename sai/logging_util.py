"""Logging helpers — redact secrets, write structured logs under data/logs."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sai.paths import ensure_data_dirs, get_sai_root, load_sai_config

_REDACT_PATTERN = re.compile(
    r"(?i)(password|api[_-]?key|api[_-]?secret|token|secret|credit[_-]?card|authorization)\s*[:=]\s*\S+"
)


def _redact(text: str) -> str:
    return _REDACT_PATTERN.sub(r"\1=[REDACTED]", text)


def _redact_obj(obj: Any) -> Any:
    cfg = load_sai_config()
    keys = set(k.lower() for k in cfg.get("logging", {}).get("redact_keys", []))
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in keys:
                out[k] = "[REDACTED]"
            else:
                out[k] = _redact_obj(v)
        return out
    if isinstance(obj, list):
        return [_redact_obj(x) for x in obj]
    if isinstance(obj, str):
        return _redact(obj)
    return obj


class SaiLogger:
    def __init__(self) -> None:
        ensure_data_dirs()
        root = get_sai_root()
        self.system_path = root / "data" / "logs" / "system.log"
        self.events_path = root / "data" / "logs" / "events.jsonl"
        self.decisions_path = root / "data" / "logs" / "decisions.jsonl"
        self.errors_path = root / "data" / "logs" / "errors.log"
        self._setup_logging()

    def _setup_logging(self) -> None:
        logger = logging.getLogger("sai")
        if logger.handlers:
            return
        logger.setLevel(logging.INFO)
        fh = logging.FileHandler(self.system_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(fh)
        # Also console lightly
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        ch.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(ch)
        self.logger = logger

    def info(self, msg: str) -> None:
        logging.getLogger("sai").info(_redact(msg))

    def error(self, msg: str) -> None:
        text = _redact(msg)
        logging.getLogger("sai").error(text)
        with self.errors_path.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat()} {text}\n")

    def event(self, event_type: str, payload: dict[str, Any]) -> None:
        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "payload": _redact_obj(payload),
        }
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def decision(self, payload: dict[str, Any]) -> None:
        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **_redact_obj(payload),
        }
        with self.decisions_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


default_logger = SaiLogger()
