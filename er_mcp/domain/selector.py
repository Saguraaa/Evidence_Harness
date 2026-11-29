from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .ledger import EvidenceLedger
from .models import Action, EvidenceState, ResearchTask
from .scenario import get_scenario_profile


@dataclass
class ActionCandidate:
    action: Action
    priority: float
    reason: str
    estimated_cost: float = 1.0
    expected_gain: float = 0.0
    risk_reduction: float = 0.0


class ActionSelector:
    """EviRoute-v0.2：场景权重 × 状态缺口 × 边际新颖度 × 风险收益 / 调用成本。"""

    def candidates(
        self,
        task: ResearchTask,
        state: EvidenceState,
        ledger: EvidenceLedger,
        completed: set[str],
        failed_counts: dict[str, int],
        action_counts: dict[str, int] | None = None,
    ) -> list[ActionCandidate]:
        out: list[ActionCandidate] = []
        action_counts = action_counts or {}
        profile = get_scenario_profile(task)
        sensitivity = _sensitivity(task)
        has_evidence = bool(ledger.evidence)
        mixed_claims = any(
            any(e.stance == "support" for e in ledger.by_claim(cid))
            and any(e.stance == "counter" for e in ledger.by_claim(cid))
            for cid in ledger.claims
        )
        debt_items = list(state.claim_debt_breakdown.values())

        def max_debt_component(key: str) -> float:
            return max(
                (float(x.get(key, 0.0)) * float(x.get("importance", 1.0)) for x in debt_items),
                default=0.0,
            )

        def add(
            action: Action,
            gap: float,
            criticality: float,
            cost: float,
            reason: str,
            risk_reduction: float = 0.0,
        ) -> None:
            max_uses = 2 if action in {Action.SEARCH_SUPPORT, Action.VERIFY_EVIDENCE} else 1
            if action_counts.get(action.value, 0) >= max_uses or failed_counts.get(action.value, 0) >= 2:
                return
            if action.value in completed and action not in {
                Action.SEARCH_SUPPORT,
                Action.VERIFY_EVIDENCE,
            }:
                return
            novelty = 1.0 / (1.0 + 0.65 * action_counts.get(action.value, 0))
            if action == Action.VERIFY_EVIDENCE:
                # 新证据必须先完成核验，再进入冲突解释或最终综合；重复核验不降低其优先级。
                novelty = 1.0
            scenario_weight = profile.action_weights.get(action, 1.0)
            risk_factor = 0.75 + 0.50 * sensitivity + 0.25 * state.decision_risk
            expected_gain = max(0.0, gap) * criticality * novelty * scenario_weight
            priority = (expected_gain * risk_factor + max(0.0, risk_reduction)) / max(cost, 0.1)
            if priority > 0.02:
                out.append(
                    ActionCandidate(
                        action,
                        round(priority, 5),
                        reason,
                        cost,
                        round(expected_gain, 5),
                        round(risk_reduction, 5),
                    )
                )

        if Action.DECOMPOSE_CLAIMS.value not in completed:
            add(Action.DECOMPOSE_CLAIMS, 1.0, 1.0, 0.5, "先拆解为可核验的原子论断")
            return sorted(out, key=lambda x: x.priority, reverse=True)

        if not ledger.claims:
            return out

        uncovered = sum(
            1
            for c in ledger.claims.values()
            if not [e for e in ledger.by_claim(c.claim_id) if e.verification_status != "rejected"]
        )
        uncovered_ratio = uncovered / max(1, len(ledger.claims))
        claim_support_gap = max_debt_component("evidence_gap")
        if not has_evidence or uncovered_ratio > 0 or state.evidence_coverage < 0.999:
            gap = max(0.10, uncovered_ratio, claim_support_gap, 1.0 - state.evidence_coverage)
            add(
                Action.SEARCH_SUPPORT,
                gap,
                1.0,
                1.0,
                f"仍有{uncovered}条论断缺少证据覆盖，执行定向支持检索",
                0.05 * gap,
            )

        counter_gap = max_debt_component("counter_gap")
        if has_evidence and state.counter_count == 0 and counter_gap > 0:
            add(
                Action.SEARCH_COUNTER,
                max(0.55, counter_gap),
                1.0,
                1.0,
                "针对仍缺少反面证据的高重要性论断搜索反例、失败复现和局限",
                0.08,
            )

        if state.unverified_evidence_count > 0:
            gap = max(
                state.unverified_evidence_count / max(1, state.evidence_count),
                max_debt_component("verification_gap"),
            )
            add(
                Action.VERIFY_EVIDENCE,
                max(1.0, gap),
                1.0,
                0.55,
                f"有{state.unverified_evidence_count}条证据尚未核验，必须更新账本状态",
                0.12 * gap,
            )

        if (
            Action.RUN_METHOD_AUDIT in profile.required_actions
            and Action.RUN_METHOD_AUDIT.value not in completed
            and has_evidence
        ):
            method_gap = max_debt_component("method_gap")
            gap = max(0.45 + 0.45 * state.decision_risk, method_gap)
            add(
                Action.RUN_METHOD_AUDIT,
                gap,
                0.95,
                1.1,
                "按当前场景审查研究设计、基线公平性、复现性和方法风险",
                0.08 * gap,
            )

        if (
            Action.AUDIT_DATASET in profile.required_actions
            and Action.AUDIT_DATASET.value not in completed
            and task.task_context
            and has_evidence
        ):
            condition_gap = max_debt_component("condition_gap")
            gap = max(
                0.20,
                1.0 - state.condition_completeness,
                1.0 - (state.condition_match or 0.0),
                condition_gap,
            )
            add(
                Action.AUDIT_DATASET,
                gap,
                0.90,
                0.9,
                "检查数据集、样本、指标和实验条件是否可比",
                0.10 * gap,
            )

        if mixed_claims and Action.RESOLVE_CONFLICT.value not in completed:
            gap = max(0.55, state.contradiction_level or 0.0, max_debt_component("conflict_gap"))
            add(
                Action.RESOLVE_CONFLICT,
                gap,
                1.0,
                0.95,
                "同一论断同时存在支持与反驳证据，需要解释是真冲突还是条件差异",
                0.15 * gap,
            )

        return sorted(out, key=lambda x: x.priority, reverse=True)

    @staticmethod
    def choose(candidates: Iterable[ActionCandidate]) -> ActionCandidate | None:
        return next(iter(candidates), None)


def _sensitivity(task: ResearchTask) -> float:
    val = str(task.constraints.get("decision_sensitivity", "medium")).lower()
    return {"low": 0.65, "medium": 0.85, "high": 1.0, "critical": 1.0}.get(val, 0.85)
