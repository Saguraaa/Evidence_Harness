from typing import Any

from er_mcp.adapters.agents.mock import MockAgentAdapter
from er_mcp.domain.models import Action, AgentResult, ResearchTask
from er_mcp.domain.orchestrator import EviRouteOrchestrator
from er_mcp.ports import NullObserver


class RecordingObserver(NullObserver):
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self.ledgers: list[dict[str, Any]] = []

    def on_case_started(self, task: ResearchTask) -> None:
        self.events.append(("case.started", task.case_id))

    def on_step_started(
        self, step: int, action: Action, agent_id: str, ledger_snapshot: dict[str, Any]
    ) -> None:
        self.events.append(("step.started", (step, action.value, agent_id)))
        self.ledgers.append(ledger_snapshot)

    def on_step_finished(self, step: int, result: AgentResult) -> None:
        self.events.append(("step.finished", (step, result.action, result.success)))

    def on_state(
        self,
        step: int,
        state_before: dict[str, Any],
        state_after: dict[str, Any],
        reason: str,
        priority: float,
    ) -> None:
        self.events.append(("state.snapshot", (step, state_before, state_after, reason, priority)))

    def on_case_finished(self, report: dict[str, Any]) -> None:
        self.events.append(("case.finished", report["case_id"]))


def test_observer_events_match_trace_in_order() -> None:
    observer = RecordingObserver()
    result = EviRouteOrchestrator(MockAgentAdapter(), mock_mode=True, observer=observer).run(
        {"question": "论文结论为何不同？", "scenario": "paper_conflict"}
    )
    expected: list[tuple[str, Any]] = [("case.started", result["case_id"])]
    for trace in result["execution_trace"]:
        step, action = trace["step"], trace["action"]
        expected.extend(
            [
                ("step.started", (step, action, trace["agent_id"])),
                ("step.finished", (step, action, trace["success"])),
                (
                    "state.snapshot",
                    (
                        step,
                        trace["state_before"],
                        trace["state_after"],
                        trace["reason"],
                        trace["priority"],
                    ),
                ),
            ]
        )
    expected.append(("case.finished", result["case_id"]))
    assert observer.events == expected
    assert observer.ledgers[0]["evidence"] == []
    assert observer.ledgers[-1]["evidence"]


def test_failed_agent_call_still_finishes_observed_step() -> None:
    class Unavailable:
        def invoke(self, action: Action, context: dict[str, Any]) -> AgentResult:
            raise TimeoutError("offline fixture")

    observer = RecordingObserver()
    report = EviRouteOrchestrator(Unavailable(), observer=observer).run({"question": "q"})
    count = len(report["execution_trace"])
    assert count > 0
    for event_name in ("step.started", "step.finished", "state.snapshot"):
        assert sum(name == event_name for name, _ in observer.events) == count
    assert all(not step["success"] for step in report["execution_trace"])
