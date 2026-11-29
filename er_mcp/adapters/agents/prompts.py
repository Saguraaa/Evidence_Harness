import json
from typing import Any

from er_mcp.domain.models import Action
from er_mcp.domain.routing import ACTION_AGENT

__all__ = ["ACTION_AGENT", "EXPECTED_FIELDS", "build_prompt", "find_json_object"]

ACTION_INSTRUCTIONS = {
    Action.DECOMPOSE_CLAIMS: "请将用户科研问题拆解为可独立核验的原子论断。返回JSON对象，字段claims为数组，每项包含claim_id、text、importance、claim_type、conditions。不要编造论文证据。",
    Action.SEARCH_SUPPORT: "请针对给定原子论断检索直接支持证据。返回JSON对象，字段evidence为数组。每项必须尽可能包含evidence_id、claim_id、source_id、study_id、title、quote、stance=support、page、section、conditions、evidence_type、url。没有证据时返回空数组，不得编造引文。",
    Action.SEARCH_COUNTER: "请主动检索反例、失败复现、局限性和反驳证据。返回JSON对象，字段evidence为数组。stance应为counter或conditional。不得把未找到反例解释为结论正确。不得编造来源或原文。",
    Action.VERIFY_EVIDENCE: "请核验账本中候选证据与论断的对应关系、原文片段、页码/章节、立场和条件。返回JSON对象，字段verification_notes为数组，每项包含evidence_id、status(verified/unverified/rejected)、note。无法访问原文时必须标记unverified。",
    Action.RUN_METHOD_AUDIT: "请审查研究方法、实验设计、基线公平性、数据泄漏风险、消融实验、统计显著性、复现条件和局限。返回JSON对象，字段findings为数组，overall_risk为low/medium/high。区分已证实问题与待核查风险。",
    Action.AUDIT_DATASET: "请审查数据集、样本规模、数据分布、评价指标、基准测试和当前任务条件匹配情况。返回JSON对象，字段findings、condition_gaps。未知字段必须标为unknown，不得推断。",
    Action.RESOLVE_CONFLICT: "请分析账本中的支持/反驳证据。先判断研究条件是否可比，再分类冲突。返回JSON对象，字段conflicts为数组，包含claim_id、classification、explanation、supported_factors、hypotheses、requires_human_review。严格区分已证实原因与假设。",
    Action.FINAL_SYNTHESIS: "请基于证据账本和各审查结果形成科研决策报告。只能引用账本中的证据ID，不得新增来源或引文。返回JSON对象，decision必须是与scenario匹配的决策标签：论文适用性使用APPLICABLE、CONDITIONALLY_APPLICABLE、NOT_APPLICABLE、INSUFFICIENT_EVIDENCE、HUMAN_REVIEW_REQUIRED；复现投入使用HIGH_REPRODUCTION_PRIORITY、MEDIUM_REPRODUCTION_PRIORITY、LOW_REPRODUCTION_PRIORITY、REPRODUCE_FIRST、NOT_RECOMMENDED；技术方案审查使用APPROVED、APPROVED_WITH_CONDITIONS、NEEDS_REVISION、REJECTED、HUMAN_REVIEW_REQUIRED；多论文冲突使用CONDITION_DIFFERENCE、UNRESOLVED_CONFLICT、NO_MATERIAL_CONFLICT、INSUFFICIENT_EVIDENCE、HUMAN_REVIEW_REQUIRED；并包含summary、recommendations、limitations、unresolved_questions、evidence_ids_used。evidence_ids_used只能填写账本中存在的证据ID。证据不足时必须明确说明。",
}


def build_prompt(action: Action, context: dict[str, Any]) -> str:
    payload = {
        "action": action.value,
        "instruction": ACTION_INSTRUCTIONS[action],
        "task": context.get("task", {}),
        "claims": context.get("claims", []),
        "ledger": context.get("ledger", {}),
        "state": context.get("state", {}),
        "previous_results": context.get("previous_results", []),
    }
    return (
        ACTION_INSTRUCTIONS[action]
        + "\n\n请严格返回JSON对象。\n任务上下文：\n"
        + json.dumps(payload, ensure_ascii=False)
    )


EXPECTED_FIELDS: dict[Action, dict[str, type]] = {
    Action.DECOMPOSE_CLAIMS: {"claims": list},
    Action.SEARCH_SUPPORT: {"evidence": list},
    Action.SEARCH_COUNTER: {"evidence": list},
    Action.VERIFY_EVIDENCE: {"verification_notes": list},
    Action.RUN_METHOD_AUDIT: {"findings": list, "overall_risk": str},
    Action.AUDIT_DATASET: {"findings": list, "condition_gaps": list},
    Action.RESOLVE_CONFLICT: {"conflicts": list},
    Action.FINAL_SYNTHESIS: {
        "decision": str,
        "summary": str,
        "recommendations": list,
        "limitations": list,
        "unresolved_questions": list,
        "evidence_ids_used": list,
    },
}


def find_json_object(text: str) -> dict[str, Any] | None:
    text = text.strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None
