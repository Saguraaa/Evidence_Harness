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


class CaseStore(Protocol):
    def create(self, task: ResearchTask, run_token: str | None, *, now: float) -> str: ...
    def claim(self, case_id: str, owner: str, *, now: float, expires_at: float) -> bool: ...
    def renew_lease(self, case_id: str, owner: str, *, now: float, expires_at: float) -> bool: ...
    def append_event(
        self,
        case_id: str,
        owner: str,
        kind: str,
        data: dict[str, Any],
        *,
        now: float,
        partial: dict[str, Any] | None = None,
    ) -> bool: ...
    def save_partial(self, case_id: str, owner: str, partial: dict[str, Any], *, now: float) -> bool: ...
    def save_result(
        self, case_id: str, owner: str, report: dict[str, Any], *, now: float, status: str = "completed"
    ) -> bool: ...
    def expire_stale(self, *, now: float) -> int: ...
    def get(self, case_id: str) -> dict[str, Any] | None: ...
    def events(self, case_id: str, after_seq: int, limit: int) -> list[dict[str, Any]]: ...


class CredentialProvider(Protocol):
    def credentials(self) -> tuple[str, str, str | None]: ...
