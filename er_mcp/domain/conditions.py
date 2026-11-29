from __future__ import annotations

from typing import Any

KEY_ALIASES = {
    "dataset": ["dataset", "数据集", "数据来源"],
    "task": ["task", "任务", "task_type"],
    "population": ["population", "研究对象", "样本"],
    "hardware": ["hardware", "硬件", "算力"],
    "evaluation_metric": ["evaluation_metric", "metric", "指标", "评价指标"],
    "baseline": ["baseline", "基线", "对照组"],
    "method": ["method", "方法", "模型"],
    "environment": ["environment", "环境", "实验环境"],
}


def normalize_conditions(data: dict[str, Any] | None) -> dict[str, Any]:
    data = data or {}
    normalized: dict[str, Any] = {}
    for canonical, aliases in KEY_ALIASES.items():
        for key in [canonical, *aliases]:
            if key in data and data[key] not in (None, "", "unknown", "未知"):
                normalized[canonical] = data[key]
                break
    return normalized


def condition_comparison(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    a, b = normalize_conditions(left), normalize_conditions(right)
    common = set(a) & set(b)
    matches, mismatches = [], []
    for key in sorted(common):
        if _norm(a[key]) == _norm(b[key]):
            matches.append(key)
        else:
            mismatches.append(key)
    return {
        "comparable": bool(matches) and not mismatches,
        "matches": matches,
        "mismatches": mismatches,
        "unknown_on_left": sorted(set(b) - set(a)),
        "unknown_on_right": sorted(set(a) - set(b)),
    }


def _norm(value: Any) -> str:
    return " ".join(str(value).strip().lower().split())


def condition_completeness(
    task_context: dict[str, Any], evidence_items: list[Any]
) -> tuple[float, float | None]:
    """未知条件不计入匹配分母；每个条件字段先聚合，避免多条证据重复加权。"""
    task = normalize_conditions(task_context)
    if not task:
        return 0.0, None

    weights = {
        "task": 1.5,
        "dataset": 1.3,
        "evaluation_metric": 1.3,
        "hardware": 0.8,
        "population": 1.0,
        "baseline": 0.8,
        "method": 1.0,
        "environment": 0.7,
    }
    observations: dict[str, list[str]] = {key: [] for key in task}
    for item in evidence_items:
        cond = normalize_conditions(getattr(item, "conditions", {}))
        for key in task:
            if key in cond:
                observations[key].append(_norm(cond[key]))

    observed_keys = [key for key, values in observations.items() if values]
    total_weight = sum(weights.get(k, 1.0) for k in task)
    observed_weight = sum(weights.get(k, 1.0) for k in observed_keys)
    completeness = observed_weight / total_weight if total_weight else 0.0
    if not observed_keys:
        return round(completeness, 4), None

    matched_weight = 0.0
    known_weight = 0.0
    for key in observed_keys:
        values = observations[key]
        weight = weights.get(key, 1.0)
        target = _norm(task[key])
        field_match_rate = sum(1 for value in values if value == target) / len(values)
        matched_weight += weight * field_match_rate
        known_weight += weight
    match = matched_weight / known_weight if known_weight else None
    return round(completeness, 4), None if match is None else round(match, 4)
