from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from er_mcp.application.cases import CaseService
from er_mcp.domain.models import Scenario


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskInput(Inputs):
    question: str = Field(min_length=1)
    scenario: Scenario = Scenario.PAPER_APPLICABILITY
    task_context: dict[str, Any] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    target_decision: str = "形成有证据依据的科研判断"
    run_token: str | None = Field(default=None, max_length=256)


class CaseInput(Inputs):
    case_id: str


class EvidenceInput(CaseInput):
    evidence_id: str


class WaitInput(CaseInput):
    timeout_s: float = Field(default=50, ge=0, le=50)


class EventsInput(CaseInput):
    after_seq: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


@dataclass(frozen=True)
class Tool:
    schema: type[Inputs]
    description: str
    handler: Callable[..., dict[str, Any]]

    def call(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.handler(**self.schema.model_validate(arguments).model_dump(mode="json"))


def build_tools(service: CaseService) -> dict[str, Tool]:
    def start(run_token: str | None = None, **task: Any) -> dict[str, Any]:
        return service.start(task, run_token)

    def run(run_token: str | None = None, **task: Any) -> dict[str, Any]:
        return service.run_sync(task, run_token)

    def get_server_info() -> dict[str, Any]:
        runner = service.runner
        return {
            "instance_id": runner.owner,
            "started_at": runner.started_at,
            "running_cases": runner.running_count(),
        }

    return {
        "get_server_info": Tool(Inputs, "Inspect runtime instance and active cases.", get_server_info),
        "run_eviroute_case": Tool(TaskInput, "运行科研证据决策流程并返回报告。", run),
        "get_case_status": Tool(CaseInput, "查询科研任务状态。", service.get_status),
        "get_case_result": Tool(CaseInput, "获取科研分析完整结果。", service.get_result),
        "get_evidence_detail": Tool(EvidenceInput, "按证据 ID 查询证据。", service.get_evidence),
        "get_execution_trace": Tool(CaseInput, "查询动作与状态变化轨迹。", service.get_trace),
        "start_case": Tool(TaskInput, "排队启动案例。", start),
        "wait_case": Tool(WaitInput, "等待案例事件或终态。", service.wait),
        "get_case_events": Tool(EventsInput, "查询指定序号之后的案例事件。", service.events),
    }
