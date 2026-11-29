from pathlib import Path
from threading import Event

from er_mcp.adapters.agents.mock import MockAgentAdapter
from er_mcp.adapters.store.sql import SqlCaseStore
from er_mcp.application.cases import CaseService
from er_mcp.application.runner import CaseRunner
from er_mcp.domain.models import Action, AgentResult


def test_run_sync_timeout_then_wait_to_completion(tmp_path: Path) -> None:
    entered, release = Event(), Event()

    class Paused(MockAgentAdapter):
        def invoke(self, action: Action, context: dict) -> AgentResult:
            entered.set()
            assert release.wait(3)
            return super().invoke(action, context)

    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    runner = CaseRunner(store, Paused(), mock_mode=True)
    service = CaseService(store, runner, wait_max_s=1, run_sync_max_s=0)
    try:
        queued = service.run_sync({"question": "q"})
        assert queued["status"] == "running"
        assert entered.wait(1)
        release.set()
        case_id = queued["case_id"]
        for _ in range(30):
            observation = service.wait(case_id, 0.5)
            if observation["status"] == "completed":
                break
        assert observation["status"] == "completed"
        result = service.get_result(case_id)["result"]
        all_events = service.events(case_id, 0, 200)["events"]
        assert [row["seq"] for row in all_events] == list(range(1, len(all_events) + 1))
        for kind in ("step.started", "step.finished", "state.snapshot"):
            assert sum(event["type"] == kind for event in all_events) == len(result["execution_trace"])
    finally:
        release.set()
        runner.close()
        store.close()


def test_expired_case_uses_degraded_report_without_subagent_calls(tmp_path: Path) -> None:
    class NeverCalled(MockAgentAdapter):
        def invoke(self, action: Action, context: dict) -> AgentResult:
            raise AssertionError("No request should start after the deadline")

    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    runner = CaseRunner(store, NeverCalled(), mock_mode=True, case_max_s=0)
    try:
        service = CaseService(store, runner, wait_max_s=1, run_sync_max_s=2)
        report = service.run_sync({"question": "q"})
        assert report["stop_reason"] == "STOP_TIME_LIMIT"
        assert report["budget_statistics"]["agent_calls"] == 0
        assert report["execution_trace"] == []
    finally:
        runner.close()
        store.close()
