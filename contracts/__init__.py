from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MessageContract(BaseModel):
    contract_version: Literal["1.0"] = "1.0"


class ErrorCode(StrEnum):
    NOT_FOUND = "not_found"
    BAD_REQUEST = "bad_request"
    CONFLICT = "conflict"
    EXTERNAL = "external_error"
    CONFIG = "configuration_error"
    FORBIDDEN = "forbidden"


class EventType(StrEnum):
    DELTA = "chat.delta"
    FINAL = "chat.final"
    ERROR = "chat.error"
    TOOL_CALL = "chat.tool_call"
    TOOL_UPDATE = "chat.tool_update"
    TOOL_RESULT = "chat.tool_result"
    PROCESSING = "chat.processing_status"
    USAGE = "chat.usage_metadata"
    USAGE_SUMMARY = "chat.usage_summary"
    CONTEXT_USAGE = "context.usage"
    REASONING = "chat.reasoning"
    ASK = "chat.ask_user_question"
    PAUSED = "chat.invocation_paused"
    INTERRUPT_RESULT = "chat.interrupt_result"
    KEEPALIVE = "keepalive"
    UNKNOWN = "agent01.event"
    ROTATED = "session.rotated"
    DETECTED = "case.detected"
    RUNNING = "case.running"
    FETCHED = "case.fetched"
    UNREACHABLE = "case.unreachable"
    STARTED = "run.started"
    FINISHED = "run.finished"
    INTERRUPTED = "run.interrupted"
    ANSWERED = "run.answered"
    EQUIVALENCE = "graph.equivalence"


class StateVector(MessageContract):
    evidence_coverage: float | None = None
    verified_evidence_coverage: float | None = None
    evidence_quality: float | None = None
    verified_evidence_quality: float | None = None
    contradiction_level: float | None = None
    condition_completeness: float | None = None
    condition_match: float | None = None
    decision_risk: float | None = None
    uncertainty: float | None = None
    claim_evidence_debt: dict[str, float] = Field(default_factory=dict)
    claim_debt_breakdown: dict[str, dict[str, float]] = Field(default_factory=dict)
    unverified_evidence_count: int | None = None
    rejected_evidence_count: int | None = None
    human_review_required: bool | None = None
    remaining_calls: int | None = None


class Step(MessageContract):
    step: int
    timestamp: datetime
    latency_ms: float
    action: str
    agent_id: str | None = None
    reason: str = ""
    priority: float | None = None
    success: bool
    summary: str = ""
    state_before: StateVector
    state_after: StateVector
    details: dict[str, Any] = Field(default_factory=dict)


class CaseSnapshot(MessageContract):
    case_id: str
    scenario: str
    trace: list[Step]
    state: StateVector
    claims: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
    evidence_ids_used: list[str]
    budget: dict[str, Any]


class Span(MessageContract):
    id: str
    parent_span_id: str | None = None
    kind: Literal["run", "tool", "case", "step", "model", "wait", "session"]
    label: str
    relation: Literal["observed", "inferred"] = "observed"
    queued_at: int | None = None
    started_at: int
    ended_at: int | None = None
    status: Literal["running", "ok", "error", "interrupted"] = "running"
    data: dict[str, Any] = Field(default_factory=dict)


class Event(MessageContract):
    id: str
    task_id: str
    conversation_id: str
    run_id: str
    source: Literal["agent01", "mas_mcp", "local"]
    type: EventType
    created_at: datetime
    timestamp_ms: int
    span_id: str | None = None
    parent_span_id: str | None = None
    relation: Literal["observed", "inferred"] = "observed"
    queued_at: int | None = None
    started_at: int | None = None
    ended_at: int | None = None
    status: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class Workspace(MessageContract):
    task_id: str
    path: str
    label: str
    created_at: str
    last_opened_at: str


class Conversation(MessageContract):
    id: str
    task_id: str
    title: str
    created_at: str
    status: str | None = None


class Run(MessageContract):
    run_id: str
    conversation_id: str
    agent_session_id: str | None = None
    agentarts_session_id: str | None = None
    user_id: str
    status: str
    request_id: str | None = None
    started_at: str
    ended_at: str | None = None
    interrupted_reason: str | None = None


class ChatMessage(MessageContract):
    id: str
    conversation_id: str
    run_id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: str


class ConversationView(MessageContract):
    messages: list[ChatMessage]
    runs: list[Run]
    events: list[Event]


class CreateConversation(MessageContract):
    title: str = Field(default="新对话", max_length=120)


class SendMessage(MessageContract):
    query: str = Field(min_length=1)


class ResumeAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_options: list[str]
    custom_input: str | None = None


class ResumeRequest(MessageContract):
    model_config = ConfigDict(extra="forbid")
    request_id: str
    status: Literal["answered", "skipped"]
    source: Literal["permission_interrupt", "confirm_interrupt", "ask_user_interrupt"]
    answers: list[ResumeAnswer] = Field(max_length=4)

    @model_validator(mode="after")
    def answered_needs_answers(self) -> Self:
        if self.status == "answered" and not self.answers:
            raise ValueError("status=answered 时 answers 至少 1 项")
        return self


class GraphNode(MessageContract):
    id: str
    kind: Literal["Source", "Excerpt", "Claim", "Answer", "Step"]
    label: str
    data: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(MessageContract):
    source: str
    target: str
    kind: str


class Graph(MessageContract):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class Equivalence(MessageContract):
    first: str
    second: str


class PerfRow(MessageContract):
    group: str
    count: int
    failure_rate: float
    p50: float
    p90: float
    p99: float
    runs: list[str]


def now() -> datetime:
    return datetime.now(UTC)


def iso() -> str:
    return now().isoformat(timespec="milliseconds")
