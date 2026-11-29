from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import Action, Decision, ResearchTask


@dataclass(frozen=True)
class ScenarioProfile:
    name: str
    action_weights: dict[Action, float]
    required_actions: tuple[Action, ...]
    description: str


_COMMON = {
    Action.SEARCH_SUPPORT: 1.0,
    Action.SEARCH_COUNTER: 1.0,
    Action.VERIFY_EVIDENCE: 1.0,
    Action.RUN_METHOD_AUDIT: 1.0,
    Action.AUDIT_DATASET: 1.0,
    Action.RESOLVE_CONFLICT: 1.0,
}

_PROFILES = {
    "paper_applicability": ScenarioProfile(
        name="paper_applicability",
        action_weights={
            **_COMMON,
            Action.SEARCH_SUPPORT: 1.10,
            Action.VERIFY_EVIDENCE: 1.20,
            Action.AUDIT_DATASET: 1.15,
            Action.RUN_METHOD_AUDIT: 0.85,
            Action.RESOLVE_CONFLICT: 1.10,
        },
        required_actions=(
            Action.SEARCH_SUPPORT,
            Action.SEARCH_COUNTER,
            Action.VERIFY_EVIDENCE,
            Action.RUN_METHOD_AUDIT,
            Action.AUDIT_DATASET,
        ),
        description="重点评估论文结论与目标任务条件的适配程度。",
    ),
    "reproduction_priority": ScenarioProfile(
        name="reproduction_priority",
        action_weights={
            **_COMMON,
            Action.RUN_METHOD_AUDIT: 1.90,
            Action.AUDIT_DATASET: 1.30,
            Action.SEARCH_SUPPORT: 0.90,
            Action.SEARCH_COUNTER: 0.70,
            Action.RESOLVE_CONFLICT: 0.50,
        },
        required_actions=(
            Action.SEARCH_SUPPORT,
            Action.SEARCH_COUNTER,
            Action.VERIFY_EVIDENCE,
            Action.RUN_METHOD_AUDIT,
            Action.AUDIT_DATASET,
        ),
        description="重点权衡预期收益、复现性、实施成本和失败风险。",
    ),
    "technical_review": ScenarioProfile(
        name="technical_review",
        action_weights={
            **_COMMON,
            Action.RUN_METHOD_AUDIT: 1.60,
            Action.SEARCH_COUNTER: 1.35,
            Action.SEARCH_SUPPORT: 0.95,
            Action.AUDIT_DATASET: 1.00,
            Action.RESOLVE_CONFLICT: 1.05,
        },
        required_actions=(
            Action.SEARCH_SUPPORT,
            Action.SEARCH_COUNTER,
            Action.VERIFY_EVIDENCE,
            Action.RUN_METHOD_AUDIT,
            Action.AUDIT_DATASET,
        ),
        description="重点检查关键论断、方法学风险、数据条件和反例。",
    ),
    "paper_conflict": ScenarioProfile(
        name="paper_conflict",
        action_weights={
            **_COMMON,
            Action.RESOLVE_CONFLICT: 1.70,
            Action.AUDIT_DATASET: 1.25,
            Action.SEARCH_COUNTER: 1.20,
            Action.RUN_METHOD_AUDIT: 0.55,
            Action.VERIFY_EVIDENCE: 1.10,
        },
        required_actions=(
            Action.SEARCH_SUPPORT,
            Action.SEARCH_COUNTER,
            Action.VERIFY_EVIDENCE,
            Action.AUDIT_DATASET,
        ),
        description="优先对齐研究条件，区分真实结果冲突与条件不一致。",
    ),
}


def get_scenario_profile(task_or_scenario: ResearchTask | str) -> ScenarioProfile:
    scenario = (
        task_or_scenario.scenario
        if isinstance(task_or_scenario, ResearchTask)
        else str(task_or_scenario)
    )
    return _PROFILES.get(scenario, _PROFILES["paper_applicability"])


def required_actions(task: ResearchTask, has_task_context: bool, has_mixed_claims: bool) -> set[Action]:
    profile = get_scenario_profile(task)
    required = set(profile.required_actions)
    if not has_task_context:
        required.discard(Action.AUDIT_DATASET)
    if has_mixed_claims:
        required.add(Action.RESOLVE_CONFLICT)
    return required


def fallback_decision(task: ResearchTask, state: Any, ledger: Any) -> str:
    scenario = task.scenario
    if not ledger.evidence or state.verified_evidence_coverage < 0.34:
        return Decision.INSUFFICIENT_EVIDENCE.value

    if scenario == "reproduction_priority":
        score = (
            0.30 * state.verified_evidence_coverage
            + 0.25 * state.verified_evidence_quality
            + 0.20 * state.condition_completeness
            + 0.15 * max(0.0, 1.0 - state.decision_risk)
            - 0.10 * min(1.0, state.unresolved_high_risk / max(1, len(ledger.claims)))
        )
        if score >= 0.72 and state.decision_risk < 0.30:
            return Decision.HIGH_REPRODUCTION_PRIORITY.value
        if score >= 0.48:
            return Decision.MEDIUM_REPRODUCTION_PRIORITY.value
        return Decision.LOW_REPRODUCTION_PRIORITY.value

    if scenario == "technical_review":
        if state.human_review_required or state.decision_risk >= 0.55:
            return Decision.NEEDS_REVISION.value
        if state.counter_count:
            return Decision.APPROVED_WITH_CONDITIONS.value
        return Decision.APPROVED.value

    if scenario == "paper_conflict":
        if any(x.get("classification") == "condition_mismatch" for x in ledger.conflict_notes):
            return Decision.CONDITION_DIFFERENCE.value
        if state.contradiction_level is not None and state.contradiction_level > 0:
            return Decision.UNRESOLVED_CONFLICT.value
        return Decision.NO_MATERIAL_CONFLICT.value

    if state.human_review_required or state.unresolved_high_risk:
        return Decision.HUMAN_REVIEW_REQUIRED.value
    if state.contradiction_level is not None and state.contradiction_level > 0:
        return Decision.CONDITIONALLY_APPLICABLE.value
    if state.condition_match == 0.0 or state.decision_risk >= 0.65:
        return Decision.NOT_APPLICABLE.value
    if state.verified_evidence_coverage >= 0.80 and state.verified_evidence_quality >= 0.65:
        return Decision.APPLICABLE.value
    return Decision.CONDITIONALLY_APPLICABLE.value
