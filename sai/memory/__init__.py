"""Memory stores — working / episodic / semantic / procedural / personal."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.paths import ensure_data_dirs, get_sai_root


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkingMemory:
    """Short-term in-process working content."""

    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def clear(self) -> None:
        self._store.clear()

    def snapshot(self) -> dict[str, Any]:
        return dict(self._store)


class EpisodicMemory:
    """Event episodes persisted in SQLite + JSONL."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        ensure_data_dirs()
        self.db_path = db_path or (get_sai_root() / "data" / "memory" / "sai_memory.db")
        self.jsonl_path = get_sai_root() / "data" / "events" / "episodes.jsonl"
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS episodes (
                        id TEXT PRIMARY KEY,
                        timestamp TEXT NOT NULL,
                        universe TEXT,
                        world_state_json TEXT,
                        decision_json TEXT,
                        action TEXT,
                        outcome TEXT,
                        evaluation TEXT
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def write_episode(
        self,
        universe: str,
        world_state: dict[str, Any],
        decision: Optional[dict[str, Any]] = None,
        action: str = "",
        outcome: str = "",
        evaluation: str = "",
        episode_id: Optional[str] = None,
    ) -> str:
        eid = episode_id or str(uuid4())
        ts = _utc_now()
        row = {
            "id": eid,
            "timestamp": ts,
            "universe": universe,
            "world_state": world_state,
            "decision": decision,
            "action": action,
            "outcome": outcome,
            "evaluation": evaluation,
        }
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO episodes
                    (id, timestamp, universe, world_state_json, decision_json, action, outcome, evaluation)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid,
                        ts,
                        universe,
                        json.dumps(world_state, ensure_ascii=False),
                        json.dumps(decision or {}, ensure_ascii=False),
                        action,
                        outcome,
                        evaluation,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self.jsonl_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return eid

    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM episodes ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            finally:
                conn.close()
        results = []
        for r in rows:
            results.append(
                {
                    "id": r["id"],
                    "timestamp": r["timestamp"],
                    "universe": r["universe"],
                    "world_state": json.loads(r["world_state_json"] or "{}"),
                    "decision": json.loads(r["decision_json"] or "{}"),
                    "action": r["action"],
                    "outcome": r["outcome"],
                    "evaluation": r["evaluation"],
                }
            )
        return results

    def update_outcome(self, episode_id: str, outcome: str, evaluation: str = "") -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "UPDATE episodes SET outcome = ?, evaluation = ? WHERE id = ?",
                    (outcome, evaluation, episode_id),
                )
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()


class SemanticMemory:
    """Long-term knowledge as JSON/Markdown files."""

    def __init__(self) -> None:
        ensure_data_dirs()
        self.root = get_sai_root() / "data" / "memory" / "semantic"
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, key: str, content: str, fmt: str = "md") -> Path:
        path = self.root / f"{key}.{fmt}"
        path.write_text(content, encoding="utf-8")
        return path

    def read(self, key: str, fmt: str = "md") -> Optional[str]:
        path = self.root / f"{key}.{fmt}"
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def list_keys(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*") if p.is_file())


class ProceduralMemory:
    """Skills / how-to procedures."""

    def __init__(self) -> None:
        ensure_data_dirs()
        self.root = get_sai_root() / "data" / "memory" / "procedural"
        self.root.mkdir(parents=True, exist_ok=True)

    def write_skill(self, name: str, steps: list[str], meta: Optional[dict] = None) -> Path:
        path = self.root / f"{name}.json"
        payload = {"name": name, "steps": steps, "meta": meta or {}, "updated": _utc_now()}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def get_skill(self, name: str) -> Optional[dict[str, Any]]:
        path = self.root / f"{name}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_skills(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*.json"))


class PersonalModel:
    """Observations about the user."""

    def __init__(self) -> None:
        ensure_data_dirs()
        self.path = get_sai_root() / "data" / "memory" / "personal" / "model.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._save({"observations": [], "preferences": {}, "updated": _utc_now()})

    def _load(self) -> dict[str, Any]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, data: dict[str, Any]) -> None:
        data["updated"] = _utc_now()
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def add_observation(self, text: str, tags: Optional[list[str]] = None) -> None:
        data = self._load()
        data.setdefault("observations", []).append(
            {"text": text, "tags": tags or [], "timestamp": _utc_now()}
        )
        self._save(data)

    def set_preference(self, key: str, value: Any) -> None:
        data = self._load()
        data.setdefault("preferences", {})[key] = value
        self._save(data)

    def get(self) -> dict[str, Any]:
        return self._load()
