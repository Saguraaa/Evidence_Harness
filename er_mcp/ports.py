from typing import Any, Protocol

from .domain.models import Action, AgentResult, ResearchTask


class AgentPort(Protocol):
    def invoke(self, action: Action, context: dict[str, Any]) -> AgentResult: ...


class RunObserver(Protocol):
    def on_case_started(self, task: ResearchTask) -> None: ...

    def on_step_started(
        self, step: int, action: Action, agent_id: str, ledger_snapshot: dict[str, Any]
    ) -> None: ...

    def on_step_finished(self, step: int, result: AgentResult) -> None: ...

    def on_state(
        self,
        step: int,
        state_before: dict[str, Any],
        state_after: dict[str, Any],
        reason: str,
        priority: float,
    ) -> None: ...

    def on_case_finished(self, report: dict[str, Any]) -> None: ...


class NullObserver(RunObserver):
    def on_case_started(self, task: ResearchTask) -> None:
        pass

    def on_step_started(
        self, step: int, action: Action, agent_id: str, ledger_snapshot: dict[str, Any]
    ) -> None:
        pass

    def on_step_finished(self, step: int, result: AgentResult) -> None:
        pass

    def on_state(
        self,
        step: int,
        state_before: dict[str, Any],
        state_after: dict[str, Any],
        reason: str,
        priority: float,
    ) -> None:
        pass

    def on_case_finished(self, report: dict[str, Any]) -> None:
        pass
