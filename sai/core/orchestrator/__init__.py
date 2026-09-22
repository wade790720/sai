"""Decision Orchestrator — Sense → Route → Reason → Decide → Interrupt → Record."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

from sai.core.context_manager import ContextManager
from sai.core.event_bus import EventBus, EventType, default_bus
from sai.core.identity import SaiIdentity
from sai.core.interrupt_manager import Decision, InterruptManager, InterruptVerdict
from sai.core.learning_engine import DecisionRecord, LearningEngine
from sai.core.memory_manager import MemoryManager
from sai.core.permissions import PermissionLayer
from sai.core.universe_router import UniverseRouter
from sai.logging_util import SaiLogger, default_logger
from sai.models import ModelRouter
from sai.paths import ensure_data_dirs, load_sai_config
from sai.runtime.heartbeat import write_loop_heartbeat
from sai.perception.sense import build_world_state
from sai.universes import Universe, discover_universes
from sai.world.world_state import WorldState, infer_interruptibility


class DecisionOrchestrator:
    def __init__(
        self,
        bus: Optional[EventBus] = None,
        logger: Optional[SaiLogger] = None,
    ) -> None:
        ensure_data_dirs()
        self.config = load_sai_config()
        self.bus = bus or default_bus
        self.logger = logger or default_logger
        self.identity = SaiIdentity.load()
        self.context = ContextManager()
        self.router = UniverseRouter(self.config)
        self.interrupt = InterruptManager(self.config)
        self.memory = MemoryManager(self.bus)
        self.learning = LearningEngine(self.memory)
        self.permissions = PermissionLayer()
        self.models = ModelRouter()
        self.universes: dict[str, Universe] = discover_universes()
        self._running = False
        self._last_result: dict[str, Any] = {}

    @property
    def running(self) -> bool:
        return self._running

    def status(self) -> dict[str, Any]:
        ws = self.context.current
        model_status = self.models.status()
        mem = self.memory.status()
        return {
            "sai_status": "running" if self._running else "stopped",
            "version": self.identity.version,
            "mode": self.identity.active_mode,
            "guardian_restricted": self.identity.guardian_restricted,
            "active_app": ws.system.active_app if ws else "n/a",
            "active_window": ws.system.active_window if ws else "n/a",
            "active_universe": ws.active_universe if ws else "n/a",
            "model_provider": model_status.get("active", "mock"),
            "memory": "OK" if mem.get("ok") else "ERROR",
            "hermes": "IGNORED (v0.1 out of scope)",
            "permissions": self.permissions.status(),
            "last_result": self._last_result,
        }

    def tick(self) -> dict[str, Any]:
        """One end-to-end cognitive loop."""
        # Sense
        world = build_world_state(include_processes=True)

        # Route
        self.router.apply(world)
        world.user.interruptibility = infer_interruptibility(
            world.system.active_app, world.active_universe
        )
        world.user.focus = world.user.interruptibility.value

        changes = self.context.update(world)
        self.bus.publish(EventType.WORLD_STATE_UPDATED, {"universe": world.active_universe})
        self.logger.event("WORLD_STATE_UPDATED", {"universe": world.active_universe, "app": world.system.active_app})

        if changes.get("app_changed"):
            self.bus.publish(
                EventType.APP_CHANGED,
                {"app": world.system.active_app, "window": world.system.active_window},
            )
        if changes.get("universe_changed"):
            self.bus.publish(EventType.UNIVERSE_CHANGED, {"universe": world.active_universe})
            for name, uni in self.universes.items():
                if name == world.active_universe:
                    uni.activate()
                else:
                    uni.deactivate()

        universe = self.universes.get(world.active_universe) or self.universes["general"]

        # Reason / Analyze
        analysis = universe.analyze(world)

        # Decide
        decision: Decision = universe.produce_decision(world, analysis)
        self.bus.publish(
            EventType.DECISION_CREATED,
            {"message": decision.message, "universe": decision.universe},
        )

        # Interrupt gate
        verdict: InterruptVerdict = self.interrupt.evaluate(decision, world)
        if verdict.approved:
            self.bus.publish(
                EventType.INTERRUPTION_APPROVED,
                {"level": verdict.level.value, "score": verdict.score},
            )
        else:
            self.bus.publish(
                EventType.INTERRUPTION_DENIED,
                {"level": verdict.level.value, "score": verdict.score},
            )

        # Record decision + memory (trim bulky process list for persistence)
        snapshot = world.snapshot()
        procs = list(snapshot.get("system", {}).get("running_processes") or [])
        if len(procs) > 40:
            snapshot["system"]["running_processes"] = procs[:40]
            snapshot["system"]["running_processes_truncated"] = True
            snapshot["system"]["running_processes_total"] = len(procs)

        record = DecisionRecord(
            universe=world.active_universe,
            world_state_snapshot=snapshot,
            recommendation=decision.message,
            confidence=decision.confidence,
            user_action="",
            outcome="",
            evaluation="",
        )
        episode_id = self.learning.record(record)

        decision_log = {
            "episode_id": episode_id,
            "universe": world.active_universe,
            "decision": decision.model_dump(),
            "verdict": verdict.model_dump(),
            "world": {
                "active_app": world.system.active_app,
                "active_window": world.system.active_window,
                "foreground_process": world.system.foreground_process,
            },
        }
        self.logger.decision(decision_log)

        result = {
            "world_state": world.snapshot(),
            "analysis": analysis,
            "decision": decision.model_dump(),
            "interrupt": verdict.model_dump(),
            "episode_id": episode_id,
            "display": verdict.approved,
        }
        self._last_result = result
        self.memory.working.set("last_tick", result)
        return result

    def run(self, once: bool = False, max_ticks: Optional[int] = None) -> dict[str, Any]:
        interval = float(self.config.get("runtime", {}).get("poll_interval_seconds", 2.0))
        self._running = True
        self.bus.publish(EventType.SYSTEM_STARTED, {"once": once})
        self.logger.info(f"Sai v{self.identity.version} started (mode={self.identity.active_mode})")

        ticks = 0
        last: dict[str, Any] = {}
        # Only a continuous loop reports a heartbeat: a one-shot `sai run` is
        # not "the loop", and would overwrite the real loop's file with a
        # stopped marker the moment it finished.
        beat = not once
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        def heartbeat(state: str) -> None:
            if beat:
                write_loop_heartbeat(
                    state=state,
                    ticks=ticks,
                    interval_s=interval,
                    started_at=started_at,
                    active_universe=(last.get("world_state") or {}).get("active_universe"),
                )

        heartbeat("running")
        try:
            while self._running:
                last = self.tick()
                ticks += 1
                heartbeat("running")
                if once or (max_ticks is not None and ticks >= max_ticks):
                    break
                time.sleep(interval)
        except KeyboardInterrupt:
            self.logger.info("Sai stopped by keyboard interrupt")
        finally:
            self._running = False
            heartbeat("stopped")
            self.bus.publish(EventType.SYSTEM_STOPPED, {"ticks": ticks})
            self.logger.info(f"Sai stopped after {ticks} tick(s)")
        return last

    def stop(self) -> None:
        self._running = False
