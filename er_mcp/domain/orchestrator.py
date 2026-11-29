from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict
from typing import Any

from er_mcp.ports import AgentPort, NullObserver, RunObserver

from .conflict import validate_conflict_note
from .ledger import EvidenceLedger
from .models import Action, AgentResult, Claim, Decision, Evidence, ExecutionTrace, ResearchTask
from .routing import ACTION_AGENT
from .scenario import fallback_decision, get_scenario_profile, required_actions
from .selector import ActionSelector
from .state import StateEvaluator

_NULL_OBSERVER = NullObserver()


class EviRouteOrchestrator:
    """EviRoute v0.2：场景感知、证据核验闭环、风险感知停止的自适应调度器。"""

    def __init__(
        self,
        agent: AgentPort,
        max_agent_calls: int = 10,
        max_rounds: int = 8,
        min_evidence_coverage: float = 0.80,
        min_evidence_quality: float = 0.35,
        *,
        mock_mode: bool = False,
        observer: RunObserver = _NULL_OBSERVER,
        deadline_reached: Callable[[], bool] | None = None,
    ) -> None:
        self.agent = agent
        self.mock_mode = mock_mode
        self.observer = observer
        self.deadline_reached = deadline_reached or (lambda: False)
        self.max_agent_calls = max(3, int(max_agent_calls))
        self.max_rounds = max(1, int(max_rounds))
        self.min_evidence_coverage = min_evidence_coverage
        self.min_evidence_quality = min_evidence_quality
        self.evaluator = StateEvaluator()
        self.selector = ActionSelector()

    def run(self, task_data: dict[str, Any] | ResearchTask) -> dict[str, Any]:
        task = task_data if isinstance(task_data, ResearchTask) else ResearchTask.from_dict(task_data)
        if not task.question:
            raise ValueError("question不能为空")
        self.observer.on_case_started(deepcopy(task))
        call_limit = min(
            self.max_agent_calls,
            max(3, int(task.constraints.get("max_agent_calls", self.max_agent_calls))),
        )
        round_limit = min(
            self.max_rounds, max(1, int(task.constraints.get("max_rounds", self.max_rounds)))
        )
        ledger = EvidenceLedger()
        traces: list[ExecutionTrace] = []
        completed: set[str] = set()
        failed_counts: dict[str, int] = {}
        action_counts: dict[str, int] = {}
        previous_results: list[dict[str, Any]] = []
        calls = total_tokens = total_latency = 0
        stop_reason = "STOP_NO_REMAINING_ACTION"
        current_state = self.evaluator.evaluate(task, ledger, call_limit, round_limit)

        if not self.deadline_reached():
            # 第一步固定为论断拆解；后续所有动作由状态和场景策略决定。
            first = self._invoke(
                1,
                Action.DECOMPOSE_CLAIMS,
                task,
                ledger,
                current_state,
                previous_results,
                call_limit - calls,
            )
            calls += first.agent_calls
            action_counts[Action.DECOMPOSE_CLAIMS.value] = 1
            total_tokens += first.estimated_tokens
            total_latency += first.latency_ms
            self._apply_result(Action.DECOMPOSE_CLAIMS, first, ledger)
            if first.success:
                completed.add(Action.DECOMPOSE_CLAIMS.value)
            else:
                failed_counts[Action.DECOMPOSE_CLAIMS.value] = 1
            after = self.evaluator.evaluate(task, ledger, call_limit - calls, round_limit)
            traces.append(
                self._trace(
                    1,
                    Action.DECOMPOSE_CLAIMS,
                    first,
                    "初始化：将科研决策问题拆解为可核验论断",
                    1.0,
                    current_state,
                    after,
                )
            )
            previous_results.append(_compact_result(first))
            current_state = after

        # 每轮根据当前状态重新生成候选动作；新证据进入账本后会使核验动作重新开放。
        for route_round in range(1, round_limit + 1):
            if self.deadline_reached():
                stop_reason = "STOP_TIME_LIMIT"
                break
            if calls >= call_limit:
                stop_reason = "STOP_BUDGET_EXHAUSTED"
                break
            candidates = self.selector.candidates(
                task, current_state, ledger, completed, failed_counts, action_counts
            )
            candidate = self.selector.choose(candidates)
            if candidate is None:
                stop_reason = self._stop_reason(current_state, ledger)
                break

            before = current_state
            evidence_before = len(ledger.evidence)
            result = self._invoke(
                route_round + 1,
                candidate.action,
                task,
                ledger,
                current_state,
                previous_results,
                call_limit - calls,
            )
            calls += result.agent_calls
            action_counts[candidate.action.value] = action_counts.get(candidate.action.value, 0) + 1
            total_tokens += result.estimated_tokens
            total_latency += result.latency_ms
            self._apply_result(candidate.action, result, ledger)

            if (
                candidate.action in {Action.SEARCH_SUPPORT, Action.SEARCH_COUNTER}
                and len(ledger.evidence) > evidence_before
            ):
                completed.discard(Action.VERIFY_EVIDENCE.value)
            if result.success:
                completed.add(candidate.action.value)
            else:
                failed_counts[candidate.action.value] = failed_counts.get(candidate.action.value, 0) + 1

            current_state = self.evaluator.evaluate(
                task, ledger, call_limit - calls, round_limit - route_round
            )
            traces.append(
                self._trace(
                    route_round + 1,
                    candidate.action,
                    result,
                    candidate.reason,
                    candidate.priority,
                    before,
                    current_state,
                )
            )
            previous_results.append(_compact_result(result))

            if result.success and self._safe_to_stop(task, current_state, ledger, completed):
                stop_reason = (
                    "STOP_WITH_HUMAN_REVIEW"
                    if current_state.human_review_required
                    else "STOP_SUFFICIENT"
                )
                break
        else:
            stop_reason = "STOP_ROUTING_LIMIT"

        # Agent07负责生成报告；若预算已耗尽，则使用经过账本校验的规则化降级报告。
        synthesis: dict[str, Any] = {}
        if self.deadline_reached():
            stop_reason = "STOP_TIME_LIMIT"
            synthesis = {"synthesis_error": "案例达到时限，使用规则化降级报告。"}
        elif calls < call_limit:
            before = current_state
            final_result = self._invoke(
                len(traces) + 1,
                Action.FINAL_SYNTHESIS,
                task,
                ledger,
                current_state,
                previous_results,
                call_limit - calls,
            )
            calls += final_result.agent_calls
            total_tokens += final_result.estimated_tokens
            total_latency += final_result.latency_ms
            synthesis = (
                final_result.data if final_result.success and isinstance(final_result.data, dict) else {}
            )
            if not final_result.success:
                synthesis["synthesis_error"] = final_result.error or "Agent07 synthesis failed"
            after = self.evaluator.evaluate(
                task, ledger, call_limit - calls, max(0, round_limit - len(traces) + 1)
            )
            traces.append(
                self._trace(
                    len(traces) + 1,
                    Action.FINAL_SYNTHESIS,
                    final_result,
                    "按当前场景整合论断、证据、审查和风险，生成决策报告",
                    1.0,
                    before,
                    after,
                )
            )
            previous_results.append(_compact_result(final_result))
        else:
            synthesis = {"synthesis_error": "调用预算已耗尽，未能调用Agent07；使用规则化降级报告。"}

        if self.deadline_reached() and stop_reason != "STOP_TIME_LIMIT":
            stop_reason = "STOP_TIME_LIMIT"
            synthesis = {"synthesis_error": "案例达到时限，使用规则化降级报告。"}

        ledger.refresh_status()
        final_state = self.evaluator.evaluate(
            task, ledger, call_limit - calls, max(0, round_limit - len(traces))
        )
        valid_evidence_ids = set(ledger.evidence)
        verified_evidence_ids = set(ledger.verified_evidence_ids())
        requested_ids = synthesis.get("evidence_ids_used", []) if isinstance(synthesis, dict) else []
        invalid_ids = [str(x) for x in requested_ids if str(x) not in valid_evidence_ids]
        unverified_ids = [
            str(x)
            for x in requested_ids
            if str(x) in valid_evidence_ids and str(x) not in verified_evidence_ids
        ]
        if requested_ids:
            evidence_ids_used = [str(x) for x in requested_ids if str(x) in verified_evidence_ids]
        else:
            evidence_ids_used = sorted(verified_evidence_ids)
        if invalid_ids:
            synthesis.setdefault("limitations", []).append(
                "Agent07返回了不存在于Evidence Ledger中的证据ID，已剔除：" + ", ".join(invalid_ids)
            )
        if unverified_ids:
            synthesis.setdefault("limitations", []).append(
                "Agent07尝试引用未核验的证据，已剔除：" + ", ".join(unverified_ids)
            )

        decision = _normalize_decision(synthesis.get("decision")) or fallback_decision(
            task, final_state, ledger
        )
        unresolved_questions = _derive_unresolved_questions(synthesis, ledger, final_state)
        integrity = {
            "all_cited_ids_exist": all(x in valid_evidence_ids for x in evidence_ids_used),
            "all_cited_ids_verified": all(x in verified_evidence_ids for x in evidence_ids_used),
            "claim_statuses_refreshed": all(
                c.status != "unassessed"
                for c in ledger.claims.values()
                if any(e.verification_status == "verified" for e in ledger.by_claim(c.claim_id))
            ),
            "validation_issue_count": len(ledger.validation_issues),
        }
        report = {
            "case_id": task.case_id,
            "status": "completed",
            "scenario": task.scenario,
            "scenario_policy": get_scenario_profile(task).description,
            "question": task.question,
            "target_decision": task.target_decision,
            "decision": decision,
            "summary": synthesis.get("summary") or _fallback_summary(decision, final_state),
            "claims": [asdict(x) for x in ledger.claims.values()],
            "evidence_ledger": ledger.to_dict(),
            "state": final_state.to_dict(),
            "method_audits": ledger.method_audits,
            "dataset_audits": ledger.dataset_audits,
            "conflict_analysis": ledger.conflict_notes,
            "recommendations": synthesis.get("recommendations", []),
            "evidence_ids_used": evidence_ids_used,
            "limitations": synthesis.get("limitations", []) + _system_limitations(ledger),
            "unresolved_questions": unresolved_questions,
            "requires_human_review": final_state.human_review_required
            or final_state.unresolved_high_risk > 0,
            "execution_trace": [asdict(x) for x in traces],
            "routing_summary": _routing_summary(traces),
            "stop_reason": stop_reason,
            "report_integrity": integrity,
            "budget_statistics": {
                "agent_calls": calls,
                "max_agent_calls": call_limit,
                "estimated_tokens": total_tokens,
                "total_agent_latency_ms": total_latency,
                "trace_steps": len(traces),
            },
            "algorithm": "EviRoute-v0.2",
            "mock_mode": self.mock_mode,
        }
        self.observer.on_case_finished(deepcopy(report))
        return report

    def _invoke(
        self,
        step: int,
        action: Action,
        task: ResearchTask,
        ledger: EvidenceLedger,
        state: Any,
        previous_results: list[dict[str, Any]],
        remaining_agent_calls: int,
    ) -> AgentResult:
        context = {
            "step": step,
            "remaining_agent_calls": remaining_agent_calls,
            "task": task.to_dict(),
            "claims": [asdict(x) for x in ledger.claims.values()],
            "ledger": ledger.to_dict(),
            "state": state.to_dict(),
            "previous_results": previous_results[-6:],
        }
        self.observer.on_step_started(step, action, ACTION_AGENT[action], deepcopy(context["ledger"]))
        try:
            result = self.agent.invoke(action, context)
        except Exception as exc:  # noqa: BLE001 - preserve the upstream failure contract
            result = AgentResult(
                agent_id="unknown",
                action=action.value,
                success=False,
                error=f"{type(exc).__name__}: {exc}",
            )
        self.observer.on_step_finished(step, deepcopy(result))
        return result

    def _apply_result(self, action: Action, result: AgentResult, ledger: EvidenceLedger) -> None:
        if not result.success:
            return
        data = result.data or {}
        if action == Action.DECOMPOSE_CLAIMS:
            claims = []
            for idx, item in enumerate(data.get("claims", []), 1):
                if isinstance(item, dict) and item.get("text"):
                    claims.append(
                        Claim(
                            claim_id=str(item.get("claim_id") or f"C{idx}"),
                            text=str(item["text"]),
                            importance=_float(item.get("importance"), 1.0),
                            claim_type=str(item.get("claim_type") or "empirical"),
                            conditions=item.get("conditions") or {},
                        )
                    )
            if not claims:
                claims = [Claim("C1", "用户提出的核心科研判断需要证据支持", 1.0)]
            ledger.add_claims(claims)
        elif action in {Action.SEARCH_SUPPORT, Action.SEARCH_COUNTER}:
            items = [
                Evidence.from_dict(x, i)
                for i, x in enumerate(data.get("evidence", []))
                if isinstance(x, dict)
            ]
            for item in items:
                if item.stance == "unknown":
                    item.stance = "support" if action == Action.SEARCH_SUPPORT else "counter"
            ledger.add_evidence(items)
        elif action == Action.VERIFY_EVIDENCE:
            ledger.apply_verification(data)
        elif action == Action.RUN_METHOD_AUDIT:
            ledger.method_audits.append(data)
        elif action == Action.AUDIT_DATASET:
            ledger.dataset_audits.append(data)
        elif action == Action.RESOLVE_CONFLICT:
            raw_notes = data.get("conflicts", [])
            evidence_rows = [asdict(e) for e in ledger.evidence.values()]
            for note in raw_notes:
                if isinstance(note, dict):
                    ledger.conflict_notes.append(validate_conflict_note(note, evidence_rows))
        ledger.refresh_status()

    def _trace(
        self,
        step: int,
        action: Action,
        result: AgentResult,
        reason: str,
        priority: float,
        before: Any,
        after: Any,
    ) -> ExecutionTrace:
        trace = ExecutionTrace(
            step=step,
            action=action.value,
            agent_id=result.agent_id,
            reason=reason,
            priority=priority,
            success=result.success,
            summary=(result.error or _summarize(result.data, result.raw_text)),
            state_before=before.to_dict(),
            state_after=after.to_dict(),
            latency_ms=result.latency_ms,
        )
        self.observer.on_state(
            step, deepcopy(trace.state_before), deepcopy(trace.state_after), reason, priority
        )
        return trace

    def _safe_to_stop(
        self, task: ResearchTask, state: Any, ledger: EvidenceLedger, completed: set[str]
    ) -> bool:
        mixed_claims = any(
            any(e.stance == "support" for e in ledger.by_claim(cid))
            and any(e.stance == "counter" for e in ledger.by_claim(cid))
            for cid in ledger.claims
        )
        required = required_actions(task, bool(task.task_context), mixed_claims)
        if not required.issubset(completed):
            return False
        if state.evidence_coverage < self.min_evidence_coverage:
            return False
        if state.verified_evidence_coverage < self.min_evidence_coverage:
            return False
        if state.verified_evidence_quality < self.min_evidence_quality:
            return False
        if state.decision_risk >= 0.85 or state.unresolved_high_risk > 0:
            return False
        if task.task_context and state.condition_completeness < 0.40:
            return False
        if state.unverified_evidence_count > 0:
            return False
        if mixed_claims and Action.RESOLVE_CONFLICT.value not in completed:  # noqa: SIM103
            return False
        return True

    @staticmethod
    def _stop_reason(state: Any, ledger: EvidenceLedger) -> str:
        if not ledger.claims:
            return "ABSTAIN_CLAIM_DECOMPOSITION_FAILED"
        if not ledger.evidence or state.verified_evidence_coverage < 0.34:
            return "ABSTAIN_INSUFFICIENT_EVIDENCE"
        if state.human_review_required or state.unresolved_high_risk > 0:
            return "STOP_WITH_HUMAN_REVIEW"
        return "STOP_NO_REMAINING_ACTION"


def _float(value: Any, default: float) -> float:
    try:
        return max(0.1, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _summarize(data: dict[str, Any], raw: str) -> str:
    if not data:
        return raw[:300] if raw else "无结构化输出"
    for key in ("summary", "message", "overall_risk", "explanation"):
        if data.get(key):
            return str(data[key])[:400]
    return f"返回字段：{', '.join(list(data.keys())[:8])}"


def _normalize_decision(value: Any) -> str | None:
    if not value:
        return None
    val = str(value).upper().strip()
    allowed = {x.value for x in Decision}
    return val if val in allowed else None


def _fallback_summary(decision: str, state: Any) -> str:
    return (
        f"系统依据当前证据账本形成初步判断：{decision}。"
        f"已核验证据覆盖度={state.verified_evidence_coverage:.2f}，"
        f"已核验证据质量={state.verified_evidence_quality:.2f}，"
        f"条件完整度={state.condition_completeness:.2f}。"
        "未知条件未被视为匹配；自动判断不替代人工复核。"
    )


def _system_limitations(ledger: EvidenceLedger) -> list[str]:
    limits = []
    if any(e.verification_status != "verified" for e in ledger.evidence.values()):
        limits.append("仍有候选证据未完成原文级核验或已被拒绝；不可将其表述为已证实依据。")
    if any(e.source_id == "UNKNOWN_SOURCE" for e in ledger.evidence.values()):
        limits.append("部分证据缺少可追溯来源标识。")
    if ledger.validation_issues:
        limits.append(
            f"账本校验发现{len(ledger.validation_issues)}项数据问题，详见evidence_ledger.validation_issues。"
        )
    return limits


def _derive_unresolved_questions(
    synthesis: dict[str, Any], ledger: EvidenceLedger, state: Any
) -> list[str]:
    questions = [str(x) for x in synthesis.get("unresolved_questions", []) if str(x).strip()]
    for claim in ledger.claims.values():
        if claim.status in {"unassessed", "pending_verification"}:
            questions.append(f"论断{claim.claim_id}尚未形成已核验证据判断：{claim.text}")
    for audit in ledger.dataset_audits:
        for gap in audit.get("condition_gaps", []):
            questions.append(f"实验条件仍缺失或未知：{gap}")
    if state.human_review_required:
        questions.append("存在需要人工复核的冲突或高风险审查项。")
    # 保序去重
    return list(dict.fromkeys(questions))


def _compact_result(result: AgentResult) -> dict[str, Any]:
    return {
        "agent_id": result.agent_id,
        "action": result.action,
        "success": result.success,
        "data": result.data,
        "error": result.error,
    }


def _routing_summary(traces: list[ExecutionTrace]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for trace in traces:
        counts[trace.agent_id] = counts.get(trace.agent_id, 0) + 1
    return {
        "agent_call_counts": counts,
        "actions": [t.action for t in traces],
        "successful_steps": sum(1 for t in traces if t.success),
        "failed_steps": sum(1 for t in traces if not t.success),
        "unique_agents": sorted(set(t.agent_id for t in traces)),  # noqa: C401
    }
