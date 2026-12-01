import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from time import monotonic, time
from typing import Any
from uuid import uuid4

from er_mcp.diagnostics import log_safe_exception
from er_mcp.domain.models import Action, AgentResult, ResearchTask
from er_mcp.domain.orchestrator import EviRouteOrchestrator
from er_mcp.ports import AgentPort, CaseStore, NullObserver

LOG = logging.getLogger(__name__)
LEASE_S = 30
HEARTBEAT_S = 10


class StoreObserver(NullObserver):
    def __init__(self, store: CaseStore, case_id: str, owner: str) -> None:
        self.store, self.case_id, self.owner = store, case_id, owner
        self.partial: dict[str, Any] = {"action": None, "state": None, "ledger_summary": None}

    def _emit(self, kind: str, data: dict[str, Any]) -> None:
        if not self.store.append_event(
            self.case_id, self.owner, kind, data, now=time(), partial=self.partial
        ):
            raise LeaseLost

    def on_step_started(
        self, step: int, action: Action, agent_id: str, ledger_snapshot: dict[str, Any]
    ) -> None:
        summary = {key: len(ledger_snapshot[key]) for key in ("claims", "evidence", "validation_issues")}
        self.partial.update(action=action.value, ledger_summary=summary)
        self._emit(
            "step.started",
            {"step": step, "action": action.value, "agent_id": agent_id, "ledger_summary": summary},
        )

    def on_step_finished(self, step: int, result: AgentResult) -> None:
        self._emit(
            "step.finished",
            {
                "step": step,
                "agent_id": result.agent_id,
                "action": result.action,
                "success": result.success,
                "latency_ms": result.latency_ms,
                "error": result.error,
                **result.observability,
                "agent_calls": result.agent_calls,
                "format_retry": result.format_retry,
                "format_failures": result.format_failures,
            },
        )

    def on_state(
        self,
        step: int,
        state_before: dict[str, Any],
        state_after: dict[str, Any],
        reason: str,
        priority: float,
    ) -> None:
        self.partial.update(state=state_after)
        self._emit(
            "state.snapshot",
            {
                "step": step,
                "state_before": state_before,
                "state_after": state_after,
                "reason": reason,
                "priority": priority,
            },
        )


class LeaseLost(RuntimeError):
    pass


class CaseRunner:
    def __init__(
        self,
        store: CaseStore,
        agent: AgentPort,
        *,
        mock_mode: bool,
        workers: int = 4,
        max_calls: int = 10,
        max_rounds: int = 8,
        case_max_s: float = 1200,
        agent_factory: Callable[[float], AgentPort] | None = None,
    ) -> None:
        self.store, self.agent, self.mock_mode = store, agent, mock_mode
        self.max_calls, self.max_rounds, self.case_max_s = max_calls, max_rounds, case_max_s
        self.agent_factory = agent_factory
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="er-case")
        self.owner = uuid4().hex
        self.started_at = datetime.now(UTC).isoformat(timespec="milliseconds")
        self.active: set[str] = set()
        self.lock = Lock()
        self.closed = Event()
        self.heartbeat = Thread(target=self._renew, name="er-case-lease", daemon=True)
        self.heartbeat.start()

    def running_count(self) -> int:
        with self.lock:
            return len(self.active)

    def submit(self, task: ResearchTask) -> None:
        self.pool.submit(self._run, task)

    def close(self) -> None:
        self.pool.shutdown(wait=True)
        self.closed.set()
        self.heartbeat.join()

    def _renew(self) -> None:
        while not self.closed.wait(HEARTBEAT_S):
            with self.lock:
                active = tuple(self.active)
            for case_id in active:
                now = time()
                try:
                    self.store.renew_lease(case_id, self.owner, now=now, expires_at=now + LEASE_S)
                except Exception as exc:  # noqa: BLE001 - fail closed on lease storage errors
                    log_safe_exception(LOG, "Case lease renewal failed", exc)

    def _run(self, task: ResearchTask) -> None:
        claimed = False
        try:
            now = time()
            claimed = self.store.claim(task.case_id, self.owner, now=now, expires_at=now + LEASE_S)
            if not claimed:
                return
            with self.lock:
                self.active.add(task.case_id)
            deadline = monotonic() + self.case_max_s
            observer = StoreObserver(self.store, task.case_id, self.owner)
            agent = self.agent_factory(deadline) if self.agent_factory else self.agent
            report = EviRouteOrchestrator(
                agent,
                max_agent_calls=self.max_calls,
                max_rounds=self.max_rounds,
                mock_mode=self.mock_mode,
                observer=observer,
                deadline_reached=lambda: monotonic() >= deadline,
            ).run(task)
            self.store.save_result(task.case_id, self.owner, report, now=time())
        except LeaseLost:
            return
        except Exception as exc:  # noqa: BLE001 - persist safe terminal failure at the worker boundary
            log_safe_exception(LOG, "Case worker failed", exc)
            if claimed:
                try:
                    self.store.save_result(
                        task.case_id,
                        self.owner,
                        {
                            "case_id": task.case_id,
                            "status": "failed",
                            "stop_reason": "RUN_ERROR",
                            "error": "Case execution failed",
                        },
                        now=time(),
                        status="failed",
                    )
                except Exception as storage_exc:  # noqa: BLE001 - log without revealing DB details
                    log_safe_exception(LOG, "Could not persist case failure", storage_exc)
        finally:
            if claimed:
                with self.lock:
                    self.active.discard(task.case_id)
