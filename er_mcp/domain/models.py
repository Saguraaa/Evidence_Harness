from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()  # noqa: UP017


class Scenario(str, Enum):
    PAPER_APPLICABILITY = "paper_applicability"
    REPRODUCTION_PRIORITY = "reproduction_priority"
    TECHNICAL_REVIEW = "technical_review"
    PAPER_CONFLICT = "paper_conflict"


class Action(str, Enum):
    DECOMPOSE_CLAIMS = "DECOMPOSE_CLAIMS"
    SEARCH_SUPPORT = "SEARCH_SUPPORT"
    SEARCH_COUNTER = "SEARCH_COUNTER"
    VERIFY_EVIDENCE = "VERIFY_EVIDENCE"
    RUN_METHOD_AUDIT = "RUN_METHOD_AUDIT"
    AUDIT_DATASET = "AUDIT_DATASET"
    RESOLVE_CONFLICT = "RESOLVE_CONFLICT"
    FINAL_SYNTHESIS = "FINAL_SYNTHESIS"


class Decision(str, Enum):
    APPLICABLE = "APPLICABLE"
    CONDITIONALLY_APPLICABLE = "CONDITIONALLY_APPLICABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    REPRODUCE_FIRST = "REPRODUCE_FIRST"
    NOT_RECOMMENDED = "NOT_RECOMMENDED"
    HIGH_REPRODUCTION_PRIORITY = "HIGH_REPRODUCTION_PRIORITY"
    MEDIUM_REPRODUCTION_PRIORITY = "MEDIUM_REPRODUCTION_PRIORITY"
    LOW_REPRODUCTION_PRIORITY = "LOW_REPRODUCTION_PRIORITY"
    APPROVED = "APPROVED"
    APPROVED_WITH_CONDITIONS = "APPROVED_WITH_CONDITIONS"
    NEEDS_REVISION = "NEEDS_REVISION"
    REJECTED = "REJECTED"
    CONDITION_DIFFERENCE = "CONDITION_DIFFERENCE"
    UNRESOLVED_CONFLICT = "UNRESOLVED_CONFLICT"
    NO_MATERIAL_CONFLICT = "NO_MATERIAL_CONFLICT"


@dataclass
class ResearchTask:
    question: str
    scenario: str = Scenario.PAPER_APPLICABILITY.value
    target_decision: str = "形成有证据依据的科研判断"
    task_context: dict[str, Any] = field(default_factory=dict)
    constraints: dict[str, Any] = field(default_factory=dict)
    case_id: str = field(default_factory=lambda: f"ER-{uuid.uuid4().hex[:10].upper()}")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResearchTask:
        return cls(
            question=str(data.get("question") or data.get("query") or "").strip(),
            scenario=str(data.get("scenario", Scenario.PAPER_APPLICABILITY.value)),
            target_decision=str(data.get("target_decision", "形成有证据依据的科研判断")),
            task_context=data.get("task_context") or data.get("context") or {},
            constraints=data.get("constraints") or {},
            case_id=str(data.get("case_id") or f"ER-{uuid.uuid4().hex[:10].upper()}"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Claim:
    claim_id: str
    text: str
    importance: float = 1.0
    claim_type: str = "empirical"
    conditions: dict[str, Any] = field(default_factory=dict)
    status: str = "unassessed"


@dataclass
class Evidence:
    evidence_id: str
    claim_id: str
    source_id: str
    title: str
    quote: str
    stance: str = "unknown"  # support / counter / conditional / unknown
    page: int | None = None
    section: str | None = None
    study_id: str | None = None
    evidence_type: str = "unknown"
    conditions: dict[str, Any] = field(default_factory=dict)
    source_quality: float | None = None
    method_quality: float | None = None
    directness: float | None = None
    traceability: float | None = None
    verification_status: str = "unverified"
    limitations: list[str] = field(default_factory=list)
    url: str | None = None
    provenance: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any], index: int = 0) -> Evidence:
        return cls(
            evidence_id=str(
                data.get("evidence_id") or data.get("id") or f"E-{uuid.uuid4().hex[:8].upper()}"
            ),
            claim_id=str(data.get("claim_id") or "C1"),
            source_id=str(data.get("source_id") or data.get("doc_id") or "UNKNOWN_SOURCE"),
            title=str(data.get("title") or data.get("document_title") or "未命名来源"),
            quote=str(data.get("quote") or data.get("span") or data.get("excerpt") or "").strip(),
            stance=str(data.get("stance") or "unknown").lower(),
            page=_to_int(data.get("page")),
            section=data.get("section"),
            study_id=data.get("study_id"),
            evidence_type=str(data.get("evidence_type") or "unknown"),
            conditions=data.get("conditions") or {},
            source_quality=_to_float(data.get("source_quality")),
            method_quality=_to_float(data.get("method_quality")),
            directness=_to_float(data.get("directness")),
            traceability=_to_float(data.get("traceability")),
            verification_status=str(data.get("verification_status") or "unverified"),
            limitations=list(data.get("limitations") or []),
            url=data.get("url"),
            provenance=data.get("provenance") or {},
        )


def _to_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        result = float(value)
        return max(0.0, min(1.0, result))
    except (TypeError, ValueError):
        return None


@dataclass
class AgentResult:
    agent_id: str
    action: str
    success: bool
    data: dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""
    error: str | None = None
    latency_ms: int = 0
    estimated_tokens: int = 0
    observability: dict[str, Any] = field(default_factory=dict)
    agent_calls: int = 1
    format_retry: bool = False
    format_failures: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ExecutionTrace:
    step: int
    action: str
    agent_id: str
    reason: str
    priority: float
    success: bool
    summary: str
    state_before: dict[str, Any]
    state_after: dict[str, Any]
    latency_ms: int = 0
    timestamp: str = field(default_factory=utc_now)


@dataclass
class EvidenceState:
    evidence_coverage: float = 0.0
    evidence_quality: float = 0.0
    contradiction_level: float | None = None
    condition_completeness: float = 0.0
    condition_match: float | None = None
    decision_risk: float = 0.5
    uncertainty: float = 1.0
    remaining_calls: int = 10
    remaining_rounds: int = 4
    evidence_count: int = 0
    independent_studies: int = 0
    support_count: int = 0
    counter_count: int = 0
    unresolved_high_risk: int = 0
    verified_evidence_count: int = 0
    verified_evidence_coverage: float = 0.0
    verified_evidence_quality: float = 0.0
    unverified_evidence_count: int = 0
    rejected_evidence_count: int = 0
    claim_resolution_rate: float = 0.0
    condition_mismatch_count: int = 0
    human_review_required: bool = False
    claim_evidence_debt: dict[str, float] = field(default_factory=dict)
    claim_debt_breakdown: dict[str, dict[str, float]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CaseRecord:
    case_id: str
    status: str
    task: dict[str, Any]
    result: dict[str, Any] | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
