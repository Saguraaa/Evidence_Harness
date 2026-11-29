from __future__ import annotations

from typing import Any

from .conditions import condition_comparison


def validate_conflict_note(note: dict[str, Any], evidence_items: list[Any]) -> dict[str, Any]:
    """Constrain Agent06's conflict label using deterministic study-condition comparison."""
    claim_id = str(note.get("claim_id", ""))
    claim_items = [e for e in evidence_items if str(e.get("claim_id", "")) == claim_id]
    supports = [e for e in claim_items if e.get("stance") == "support"]
    counters = [e for e in claim_items if e.get("stance") == "counter"]
    pairs = [(a, b) for a in supports for b in counters]
    comparable = []
    mismatches: set[str] = set()
    common_matches: set[str] = set()
    for left, right in pairs:
        result = condition_comparison(left.get("conditions", {}), right.get("conditions", {}))
        if result["comparable"]:
            comparable.append((left, right))
            common_matches.update(result["matches"])
        mismatches.update(result["mismatches"])

    agent_classification = str(note.get("classification", "unspecified"))
    if not pairs:
        classification = "insufficient_comparable_evidence"
    elif not comparable:
        classification = "condition_mismatch"
    elif len(comparable) == len(pairs):
        classification = "comparable_result_conflict"
    else:
        classification = "mixed_comparability"

    validated = dict(note)
    if agent_classification != classification:
        validated["agent_classification"] = agent_classification
    validated["classification"] = classification
    validated["supported_factors"] = sorted(common_matches)
    validated["mismatches"] = sorted(mismatches)
    validated["requires_human_review"] = classification in {
        "comparable_result_conflict",
        "mixed_comparability",
    }
    validated["validation_basis"] = {
        "cross_stance_pair_count": len(pairs),
        "comparable_pair_count": len(comparable),
        "non_comparable_pair_count": len(pairs) - len(comparable),
    }
    return validated
