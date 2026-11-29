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


def test_worker_failure_is_sanitized_in_logs_result_and_event(tmp_path: Path, caplog) -> None:
    def broken_factory(_deadline: float):
        raise RuntimeError("fixture-secret-never-expose")

    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    runner = CaseRunner(store, MockAgentAdapter(), mock_mode=True, agent_factory=broken_factory)
    try:
        service = CaseService(store, runner, wait_max_s=1, run_sync_max_s=2)
        report = service.run_sync({"question": "q"})
        assert report["status"] == "failed"
        assert report["error"] == "Case execution failed"
        events = service.events(report["case_id"], 0, 20)["events"]
        assert events[-1]["type"] == "case.finished"
        assert events[-1]["data"]["error"] == report["error"]
        assert "RuntimeError" in caplog.text and "in broken_factory" in caplog.text
        assert "fixture-secret-never-expose" not in caplog.text + repr((report, events))
    finally:
        runner.close()
        store.close()


def test_wait_polls_half_seconds_and_throttles_sweep(tmp_path: Path, monkeypatch) -> None:
    from er_mcp.application import cases
    from er_mcp.domain.models import ResearchTask

    clock = 0.0
    sleeps = []
    sweeps = []

    def advance(duration: float) -> None:
        nonlocal clock
        sleeps.append(duration)
        clock += duration

    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    runner = CaseRunner(store, MockAgentAdapter(), mock_mode=True)
    monkeypatch.setattr(cases, "monotonic", lambda: clock)
    monkeypatch.setattr(cases, "sleep", advance)
    monkeypatch.setattr(store, "expire_stale", lambda *, now: sweeps.append(clock))
    try:
        service = CaseService(store, runner, wait_max_s=10, run_sync_max_s=10)
        case_id = store.create(ResearchTask.from_dict({"question": "q"}), None, now=1)
        assert service.wait(case_id, 5.25)["status"] == "queued"
        assert sleeps == [0.5] * 10 + [0.25]
        assert sweeps == [0, 5]
        service.start({"question": "other"})
        service.get_status(case_id)
        assert sweeps == [0, 5]
    finally:
        runner.close()
        store.close()


def test_format_retry_counts_against_case_budget_and_emits_evidence(tmp_path: Path) -> None:
    remaining: list[int] = []
    diagnostic = {"reason": "not_json_object", "answer": "bad"}

    class Retried(MockAgentAdapter):
        def invoke(self, action: Action, context: dict) -> AgentResult:
            remaining.append(context["remaining_agent_calls"])
            result = super().invoke(action, context)
            if len(remaining) == 1:
                result.agent_calls = 2
                result.format_retry = True
                result.format_failures.append(diagnostic)
            return result

    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    runner = CaseRunner(store, Retried(), mock_mode=True, max_calls=3)
    try:
        service = CaseService(store, runner, wait_max_s=1, run_sync_max_s=2)
        report = service.run_sync({"question": "q"})
        assert remaining == [3, 1]
        assert report["budget_statistics"]["agent_calls"] == 3
        events = service.events(report["case_id"], 0, 20)["events"]
        first = next(event["data"] for event in events if event["type"] == "step.finished")
        assert first["format_retry"] is True
        assert first["agent_calls"] == 2
        assert first["format_failures"] == [diagnostic]
    finally:
        runner.close()
        store.close()
