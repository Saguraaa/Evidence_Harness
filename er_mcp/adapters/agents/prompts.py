import json
import re
from typing import Any

from er_mcp.domain.models import Action
from er_mcp.domain.routing import ACTION_AGENT

__all__ = ["ACTION_AGENT", "EXPECTED_FIELDS", "build_prompt", "find_json_object"]

EVIDENCE_FIELDS = (
    "返回 JSON 对象，evidence 为对象数组。每项含 evidence_id、claim_id、source_id、title、quote、"
    "stance、evidence_type（均为字符串）、conditions（对象）、page（整数或 null）；"
    "study_id、section、url 为字符串或 null。若给出 source_quality、method_quality、directness、"
    "traceability，使用数值或 null；limitations 为字符串数组，provenance 为对象，"
    "verification_status 为字符串，未经核验填 unverified。没有可核验候选证据时返回空数组；"
    "不得编造来源、引文、页码或链接。"
)

ACTION_INSTRUCTIONS = {
    Action.DECOMPOSE_CLAIMS: (
        "请将科研问题拆解为可独立核验的原子论断。返回 JSON 对象，claims 为对象数组；"
        "每项包含 claim_id、text、claim_type（字符串）、importance（数值）、conditions（对象）。"
        "不要编造论文证据。"
    ),
    Action.SEARCH_SUPPORT: "请检索直接支持给定论断的证据，stance 为 support。" + EVIDENCE_FIELDS,
    Action.SEARCH_COUNTER: (
        "请检索反例、失败复现和局限，stance 为 counter 或 conditional。"
        "不得把未找到反例解释为结论正确。" + EVIDENCE_FIELDS
    ),
    Action.VERIFY_EVIDENCE: (
        "核验候选证据与论断的对应关系、原文、页码/章节、立场和条件。返回 JSON 对象，"
        "verification_notes 为对象数组，每项有 evidence_id（账本中已有的字符串 ID）、"
        "status（字符串，仅 verified、unverified 或 rejected）、note（字符串）。"
        "若同时给出 verified_evidence_ids 或 rejected_evidence_ids，必须为账本已有 ID 的字符串数组，"
        "且与 verification_notes 一致。无法访问原文时只能标为 unverified。"
    ),
    Action.RUN_METHOD_AUDIT: (
        "审查实验设计、基线公平性、数据泄漏、消融、统计显著性、复现条件和局限。"
        "返回 JSON 对象，findings 为对象数组；每项含 dimension、status、severity、finding（字符串），"
        "以及 evidence_ids（账本证据 ID 的字符串数组）；severity 为 low、medium、high、critical 或 unknown。"
        "overall_risk 为字符串 low、medium 或 high，missing_information 为字符串数组。"
        "区分已证实问题和待核查风险，不编造信息。"
    ),
    Action.AUDIT_DATASET: (
        "审查数据集版本、样本量、划分、分布、评价指标、基准测试及任务条件匹配。"
        "返回 JSON 对象，findings 为对象数组，不得用按维度索引的对象替代数组。"
        "每项包含 dimension、status、severity、finding，均为字符串；"
        "status 使用 match、mismatch、fail、failed 或 unknown，severity 使用 low、medium、high、critical 或 unknown。"
        "condition_gaps 为字符串数组；逐项说明缺失条件，未知信息明确标为 unknown，不得推断或补齐。"
    ),
    Action.RESOLVE_CONFLICT: (
        "先判断支持/反驳证据的研究条件是否可比，再对冲突分类。返回 JSON 对象，conflicts 为对象数组；"
        "每项包含 claim_id、classification、explanation（字符串）、supported_factors、hypotheses（字符串数组）、"
        "requires_human_review（布尔值）。明确区分已证实原因和假设。"
    ),
    Action.FINAL_SYNTHESIS: (
        "基于证据账本和审查结果形成报告。返回 JSON 对象，decision、summary 为字符串，"
        "recommendations、limitations、unresolved_questions、evidence_ids_used 均为字符串数组。"
        "decision 必须匹配 scenario：论文适用性使用 APPLICABLE、CONDITIONALLY_APPLICABLE、NOT_APPLICABLE、"
        "INSUFFICIENT_EVIDENCE、HUMAN_REVIEW_REQUIRED；复现投入使用 HIGH_REPRODUCTION_PRIORITY、"
        "MEDIUM_REPRODUCTION_PRIORITY、LOW_REPRODUCTION_PRIORITY、REPRODUCE_FIRST、NOT_RECOMMENDED；"
        "技术方案审查使用 APPROVED、APPROVED_WITH_CONDITIONS、NEEDS_REVISION、REJECTED、HUMAN_REVIEW_REQUIRED；"
        "多论文冲突使用 CONDITION_DIFFERENCE、UNRESOLVED_CONFLICT、NO_MATERIAL_CONFLICT、INSUFFICIENT_EVIDENCE、"
        "HUMAN_REVIEW_REQUIRED。evidence_ids_used 只能填账本已有 ID；不得新增来源或引文。证据不足时明确说明。"
    ),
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
        + '\n\n只输出一个 JSON 对象，不要输出任何说明文字；字符串内的英文双引号必须转义（\\"）。'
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


_FENCE = re.compile(
    r"^[ \t]*```(?:json)?[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.MULTILINE | re.DOTALL | re.IGNORECASE
)


def _reject_constant(value: str) -> None:
    raise ValueError("Non-standard JSON constant")


def inspect_json_object(text: str) -> tuple[dict[str, Any] | None, json.JSONDecodeError | None]:
    decoder = json.JSONDecoder(parse_constant=_reject_constant)
    blocks = list(_FENCE.finditer(text))
    best: json.JSONDecodeError | None = None
    if blocks:
        candidates = ((m[1].strip(), m.start(1) + len(m[1]) - len(m[1].lstrip())) for m in blocks)
    else:
        candidates = ((text[m.start() :], m.start()) for m in re.finditer(r"\{", text))
    for segment, offset in candidates:
        try:
            value = decoder.decode(segment) if blocks else decoder.raw_decode(segment)[0]
            if isinstance(value, dict):
                return value, None
            error = json.JSONDecodeError("Expected a JSON object", text, offset)
        except json.JSONDecodeError as exc:
            error = json.JSONDecodeError(exc.msg, text, offset + exc.pos)
        except (ValueError, RecursionError):
            error = json.JSONDecodeError("Invalid JSON value or excessive nesting", text, offset)
        if best is None or error.pos > best.pos:
            best = error
    if best is None:
        best = json.JSONDecodeError("Expected a JSON object", text, len(text) - len(text.lstrip()))
    return None, best


def find_json_object(text: str) -> dict[str, Any] | None:
    return inspect_json_object(text)[0]
