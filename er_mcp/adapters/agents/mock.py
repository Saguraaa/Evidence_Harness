from __future__ import annotations

import time
from typing import Any

from er_mcp.domain.conditions import condition_comparison
from er_mcp.domain.models import Action, AgentResult
from er_mcp.domain.routing import ACTION_AGENT
from er_mcp.ports import AgentPort


class MockAgentAdapter(AgentPort):
    """场景感知Mock Agent：只用于验证路由分支、账本状态和报告结构，不代表真实科研评测。"""

    def invoke(self, action: Action, context: dict[str, Any]) -> AgentResult:
        started = time.perf_counter()
        task = context.get("task", {})
        scenario = task.get("scenario", "paper_applicability")
        case_id = task.get("case_id", "MOCK-CASE")
        agent_id = ACTION_AGENT[action]
        question = task.get("question", "科研方法是否适用")
        evidence = context.get("ledger", {}).get("evidence", [])

        if action == Action.DECOMPOSE_CLAIMS:
            data = {"claims": _claims_for(scenario, question)}
        elif action == Action.SEARCH_SUPPORT:
            existing = {x.get("evidence_id") for x in evidence}
            data = {
                "evidence": [
                    x for x in _support_evidence(scenario, case_id) if x["evidence_id"] not in existing
                ]
            }
        elif action == Action.SEARCH_COUNTER:
            existing = {x.get("evidence_id") for x in evidence}
            data = {
                "evidence": [
                    x for x in _counter_evidence(scenario, case_id) if x["evidence_id"] not in existing
                ]
            }
        elif action == Action.VERIFY_EVIDENCE:
            ids = [x.get("evidence_id") for x in evidence if x.get("verification_status") != "rejected"]
            data = {
                "verified_evidence_ids": ids,
                "verification_notes": [
                    {
                        "evidence_id": x,
                        "status": "verified",
                        "note": "Mock核验：仅验证结构化字段与来源定位字段存在；真实部署必须核对知识库原文。",
                    }
                    for x in ids
                ],
            }
        elif action == Action.RUN_METHOD_AUDIT:
            data = _method_audit(scenario)
        elif action == Action.AUDIT_DATASET:
            data = _dataset_audit(scenario)
        elif action == Action.RESOLVE_CONFLICT:
            data = {"conflicts": _resolve_conflicts(evidence)}
        elif action == Action.FINAL_SYNTHESIS:
            data = _synthesis(scenario)
        else:
            data = {"message": f"No mock implementation for {action.value}"}

        elapsed = max(1, int((time.perf_counter() - started) * 1000))
        return AgentResult(
            agent_id=agent_id,
            action=action.value,
            success=True,
            data=data,
            latency_ms=elapsed,
            estimated_tokens=250,
        )


def _claims_for(scenario: str, question: str) -> list[dict[str, Any]]:
    if scenario == "reproduction_priority":
        return [
            {
                "claim_id": "C1",
                "text": "该方法在目标任务上具有可重复的性能收益",
                "importance": 1.0,
                "claim_type": "empirical",
            },
            {
                "claim_id": "C2",
                "text": "复现所需代码、数据和实验细节足够完整",
                "importance": 0.95,
                "claim_type": "reproducibility",
            },
            {
                "claim_id": "C3",
                "text": "复现成本与当前资源预算相匹配",
                "importance": 0.9,
                "claim_type": "cost",
            },
        ]
    if scenario == "technical_review":
        return [
            {
                "claim_id": "C1",
                "text": "技术方案能够达到声明的性能目标",
                "importance": 1.0,
                "claim_type": "empirical",
            },
            {
                "claim_id": "C2",
                "text": "方案采用的对照基线和评估设置公平",
                "importance": 0.95,
                "claim_type": "methodological",
            },
            {
                "claim_id": "C3",
                "text": "方案的数据处理与验证流程不存在明显泄漏风险",
                "importance": 0.9,
                "claim_type": "risk",
            },
        ]
    if scenario == "paper_conflict":
        return [
            {
                "claim_id": "C1",
                "text": "两项研究对同一方法效果给出了相互冲突的结果",
                "importance": 1.0,
                "claim_type": "conflict",
            },
            {
                "claim_id": "C2",
                "text": "两项研究的实验条件具有可比性",
                "importance": 0.95,
                "claim_type": "applicability",
            },
            {
                "claim_id": "C3",
                "text": "评价指标与实验设置足以支持直接比较",
                "importance": 0.85,
                "claim_type": "methodological",
            },
        ]
    return [
        {
            "claim_id": "C1",
            "text": f"{question}所涉及的方法在目标任务上有效",
            "importance": 1.0,
            "claim_type": "empirical",
        },
        {
            "claim_id": "C2",
            "text": "论文实验条件与当前任务条件具有可比性",
            "importance": 0.9,
            "claim_type": "applicability",
        },
        {
            "claim_id": "C3",
            "text": "现有实验设计足以支持论文的核心结论",
            "importance": 0.85,
            "claim_type": "methodological",
        },
    ]


def _ev(
    case_id: str,
    suffix: str,
    claim_id: str,
    source_id: str,
    study_id: str,
    title: str,
    quote: str,
    stance: str,
    page: int,
    section: str,
    conditions: dict[str, Any],
    quality: float = 0.8,
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "evidence_id": f"{case_id}-{suffix}",
        "claim_id": claim_id,
        "source_id": source_id,
        "study_id": study_id,
        "title": title,
        "quote": quote,
        "stance": stance,
        "page": page,
        "section": section,
        "evidence_type": "reproduction" if "复现" in title else "experiment",
        "conditions": conditions,
        "source_quality": quality,
        "method_quality": quality - 0.05,
        "directness": min(0.95, quality + 0.08),
        "traceability": 0.9,
        "verification_status": "unverified",
        "limitations": limitations or [],
        "provenance": {"mock": True},
    }


def _support_evidence(scenario: str, case_id: str) -> list[dict[str, Any]]:
    if scenario == "reproduction_priority":
        return [
            _ev(
                case_id,
                "E1",
                "C1",
                "MOCK-REP-A",
                "MOCK-REP-STUDY-A",
                "复现研究A（模拟）",
                "在一个公开基准上报告了相对基线的性能提升。",
                "support",
                4,
                "Results",
                {
                    "dataset": "Dataset-A",
                    "task": "classification",
                    "evaluation_metric": "F1",
                    "method": "Method-X",
                },
                0.78,
            ),
            _ev(
                case_id,
                "E2",
                "C2",
                "MOCK-REP-A",
                "MOCK-REP-STUDY-A",
                "复现研究A（模拟）",
                "提供了部分实现代码，但缺少完整运行配置。",
                "conditional",
                5,
                "Implementation",
                {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"},
                0.72,
            ),
            _ev(
                case_id,
                "E3",
                "C3",
                "MOCK-REP-C",
                "MOCK-REP-STUDY-C",
                "资源评估C（模拟）",
                "方法训练阶段需要多卡GPU和较长调参时间，成本可能较高。",
                "conditional",
                7,
                "Cost",
                {
                    "dataset": "Dataset-A",
                    "task": "classification",
                    "evaluation_metric": "F1",
                    "hardware": "8xGPU",
                },
                0.75,
            ),
        ]
    if scenario == "technical_review":
        return [
            _ev(
                case_id,
                "E1",
                "C1",
                "MOCK-DESIGN-A",
                "MOCK-DESIGN-STUDY-A",
                "方案测试记录A（模拟）",
                "在给定测试集上达到方案声明的平均延迟目标。",
                "support",
                2,
                "Performance",
                {"task": "classification", "dataset": "Dataset-A", "evaluation_metric": "F1"},
                0.82,
            ),
            _ev(
                case_id,
                "E2",
                "C2",
                "MOCK-DESIGN-A",
                "MOCK-DESIGN-STUDY-A",
                "方案测试记录A（模拟）",
                "报告使用了统一测试集，但没有完整披露基线调参预算。",
                "conditional",
                3,
                "Baseline",
                {"task": "classification", "dataset": "Dataset-A", "evaluation_metric": "F1"},
                0.76,
            ),
            _ev(
                case_id,
                "E3",
                "C3",
                "MOCK-DESIGN-B",
                "MOCK-DESIGN-STUDY-B",
                "数据流程说明B（模拟）",
                "文档描述了数据切分流程，但未说明是否按主体分组。",
                "conditional",
                4,
                "Data split",
                {"task": "classification", "dataset": "Dataset-A"},
                0.70,
            ),
        ]
    if scenario == "paper_conflict":
        return [
            _ev(
                case_id,
                "E1",
                "C1",
                "MOCK-CONFLICT-A",
                "MOCK-CONFLICT-STUDY-A",
                "论文A（模拟）",
                "方法在Dataset-A上以F1指标优于基线。",
                "support",
                4,
                "Experiments",
                {
                    "dataset": "Dataset-A",
                    "task": "classification",
                    "evaluation_metric": "F1",
                    "method": "Method-X",
                },
                0.82,
            ),
            _ev(
                case_id,
                "E2",
                "C2",
                "MOCK-CONFLICT-A",
                "MOCK-CONFLICT-STUDY-A",
                "论文A（模拟）",
                "实验采用Dataset-A与F1指标。",
                "conditional",
                3,
                "Setup",
                {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"},
                0.80,
            ),
            _ev(
                case_id,
                "E3",
                "C3",
                "MOCK-CONFLICT-A",
                "MOCK-CONFLICT-STUDY-A",
                "论文A（模拟）",
                "报告了单次主实验结果。",
                "conditional",
                5,
                "Results",
                {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"},
                0.72,
            ),
        ]
    return [
        _ev(
            case_id,
            "E1",
            "C1",
            "MOCK-PAPER-A",
            "MOCK-STUDY-A",
            "示例论文A（模拟数据）",
            "在目标基准任务上，所提出方法取得了优于基线的结果。",
            "support",
            4,
            "Experiments",
            {
                "dataset": "Dataset-A",
                "task": "classification",
                "evaluation_metric": "F1",
                "method": "Method-X",
            },
            0.80,
        ),
        _ev(
            case_id,
            "E2",
            "C2",
            "MOCK-PAPER-A",
            "MOCK-STUDY-A",
            "示例论文A（模拟数据）",
            "实验采用Dataset-A与F1指标进行评估。",
            "conditional",
            3,
            "Setup",
            {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"},
            0.80,
        ),
        _ev(
            case_id,
            "E3",
            "C3",
            "MOCK-PAPER-C",
            "MOCK-STUDY-C",
            "示例论文C（模拟数据）",
            "研究报告了消融实验，但未充分说明随机种子和重复次数。",
            "conditional",
            5,
            "Ablation",
            {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"},
            0.75,
        ),
    ]


def _counter_evidence(scenario: str, case_id: str) -> list[dict[str, Any]]:
    if scenario == "reproduction_priority":
        return [
            _ev(
                case_id,
                "E4",
                "C1",
                "MOCK-REP-B",
                "MOCK-REP-STUDY-B",
                "独立复现研究B（模拟）",
                "在相同基准设置下，独立复现实验未观察到稳定性能提升。",
                "counter",
                6,
                "Reproduction",
                {
                    "dataset": "Dataset-A",
                    "task": "classification",
                    "evaluation_metric": "F1",
                    "method": "Method-X",
                },
                0.82,
                ["模拟反例，不代表真实文献"],
            )
        ]
    if scenario == "technical_review":
        return [
            _ev(
                case_id,
                "E4",
                "C2",
                "MOCK-DESIGN-C",
                "MOCK-DESIGN-STUDY-C",
                "独立审查记录C（模拟）",
                "基线模型的调参预算低于被审查方案，比较可能不公平。",
                "counter",
                6,
                "Baseline audit",
                {"task": "classification", "dataset": "Dataset-A", "evaluation_metric": "F1"},
                0.84,
            )
        ]
    if scenario == "paper_conflict":
        return [
            _ev(
                case_id,
                "E4",
                "C1",
                "MOCK-CONFLICT-B",
                "MOCK-CONFLICT-STUDY-B",
                "论文B（模拟）",
                "方法在Dataset-B上以AUC指标未超过基线。",
                "counter",
                6,
                "Experiments",
                {
                    "dataset": "Dataset-B",
                    "task": "classification",
                    "evaluation_metric": "AUC",
                    "method": "Method-X",
                },
                0.80,
                ["与论文A的实验条件不同"],
            )
        ]
    return [
        _ev(
            case_id,
            "E4",
            "C1",
            "MOCK-PAPER-B",
            "MOCK-STUDY-B",
            "示例论文B（模拟数据）",
            "在相同基准任务设置下，复现实验未观察到稳定的性能提升。",
            "counter",
            6,
            "Reproduction",
            {
                "dataset": "Dataset-A",
                "task": "classification",
                "evaluation_metric": "F1",
                "method": "Method-X",
            },
            0.78,
            ["模拟反例，不代表真实文献"],
        )
    ]


def _method_audit(scenario: str) -> dict[str, Any]:
    if scenario in {"reproduction_priority", "technical_review"}:
        return {
            "findings": [
                {
                    "dimension": "reproducibility",
                    "status": "needs_review",
                    "severity": "high",
                    "finding": "关键实现细节或重复实验信息不足，可能影响结果复现。",
                },
                {
                    "dimension": "baseline_fairness",
                    "status": "needs_review",
                    "severity": "medium",
                    "finding": "需要确认基线调参预算和数据划分是否一致。",
                },
            ],
            "overall_risk": "high",
        }
    return {
        "findings": [
            {
                "dimension": "baseline_fairness",
                "status": "needs_review",
                "severity": "medium",
                "finding": "需确认基线模型的调参预算和训练数据划分是否一致。",
            },
            {
                "dimension": "reproducibility",
                "status": "partial",
                "severity": "medium",
                "finding": "建议补充随机种子、软件版本和硬件环境。",
            },
        ],
        "overall_risk": "medium",
    }


def _dataset_audit(scenario: str) -> dict[str, Any]:
    if scenario == "paper_conflict":
        return {
            "findings": [
                {
                    "dimension": "dataset_match",
                    "status": "mismatch",
                    "severity": "medium",
                    "finding": "两项研究使用不同数据集标识，不能直接外推为同条件冲突。",
                },
                {
                    "dimension": "metric_match",
                    "status": "mismatch",
                    "severity": "medium",
                    "finding": "两项研究分别报告F1与AUC，评价指标不可直接等同。",
                },
            ],
            "condition_gaps": ["cross-study dataset comparability", "metric harmonization"],
        }
    if scenario == "technical_review":
        return {
            "findings": [
                {"dimension": "dataset_match", "status": "match", "finding": "方案测试使用Dataset-A。"},
                {
                    "dimension": "sample_size",
                    "status": "unknown",
                    "finding": "未提供完整样本规模与分层信息。",
                },
                {
                    "dimension": "data_split",
                    "status": "needs_review",
                    "severity": "high",
                    "finding": "需要确认切分是否按主体隔离以避免泄漏。",
                },
            ],
            "condition_gaps": ["sample_size", "subject-level split"],
        }
    return {
        "findings": [
            {
                "dimension": "dataset_match",
                "status": "match",
                "finding": "模拟案例中论文与目标任务使用相同数据集标识。",
            },
            {"dimension": "metric_match", "status": "match", "finding": "模拟案例中评价指标一致。"},
            {
                "dimension": "sample_size",
                "status": "unknown",
                "finding": "样本规模未提供，不能推定相同。",
            },
        ],
        "condition_gaps": ["sample_size", "hardware"],
    }


def _resolve_conflicts(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    conflicts = []
    claim_ids = sorted({x.get("claim_id") for x in evidence})  # type: ignore[type-var]
    for claim_id in claim_ids:
        items = [x for x in evidence if x.get("claim_id") == claim_id]
        supports = [x for x in items if x.get("stance") == "support"]
        counters = [x for x in items if x.get("stance") == "counter"]
        for left in supports:
            for right in counters:
                comparison = condition_comparison(
                    left.get("conditions", {}), right.get("conditions", {})
                )
                if comparison["comparable"]:
                    classification = "comparable_result_conflict"
                    explanation = "模拟证据在共同且一致的实验条件下呈现不同结果；需进一步检查实现细节、随机性和统计功效。"
                else:
                    classification = "condition_mismatch"
                    explanation = (
                        "两项证据的已报告条件存在差异，当前不能将其视为同条件下的真实结果冲突。"
                    )
                conflicts.append(
                    {
                        "claim_id": claim_id,
                        "classification": classification,
                        "explanation": explanation,
                        "supported_factors": comparison["matches"],
                        "mismatches": comparison["mismatches"],
                        "hypotheses": comparison["mismatches"]
                        or ["实现细节差异", "随机性", "统计功效不足"],
                        "requires_human_review": classification == "comparable_result_conflict",
                    }
                )
    return conflicts


def _synthesis(scenario: str) -> dict[str, Any]:
    if scenario == "reproduction_priority":
        return {
            "decision": "LOW_REPRODUCTION_PRIORITY",
            "summary": "模拟审查显示预期收益尚有支持，但复现性信息不完整且资源成本较高，不建议优先投入完整复现。",
            "recommendations": [
                "先索取完整代码与配置",
                "进行小规模可行性实验",
                "在预算明确后重新评估复现优先级",
            ],
            "limitations": ["全部内容为Mock合成数据，不代表真实文献结论。"],
        }
    if scenario == "technical_review":
        return {
            "decision": "NEEDS_REVISION",
            "summary": "模拟审查发现基线公平性与数据切分仍有高风险待核验项，建议修订后再进入验收。",
            "recommendations": ["统一基线调参预算", "补充主体级数据切分说明", "增加独立复核与泄漏检查"],
            "limitations": ["全部内容为Mock合成数据，不代表真实技术方案审查结论。"],
        }
    if scenario == "paper_conflict":
        return {
            "decision": "CONDITION_DIFFERENCE",
            "summary": "模拟结果显示两项研究的数据集和评价指标不同，当前更适合解释为条件差异，而非同条件下的真实结果冲突。",
            "recommendations": [
                "统一数据集与评价指标",
                "对齐样本和实验设置",
                "在同一协议下进行受控复现",
            ],
            "limitations": ["全部内容为Mock合成数据，不代表真实文献结论。"],
        }
    return {
        "decision": "CONDITIONALLY_APPLICABLE",
        "summary": "模拟结果存在支持与反驳证据，且部分实验条件尚未充分报告；只能形成条件性判断，需核验原文并完成受控复现实验。",
        "recommendations": [
            "核验来源原文和实验条件",
            "统一数据划分、基线和评价指标",
            "进行多随机种子重复实验",
        ],
        "limitations": ["全部内容为Mock合成数据，不可作为科研事实引用。"],
    }
