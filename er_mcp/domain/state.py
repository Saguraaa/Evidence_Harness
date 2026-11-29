from __future__ import annotations

from itertools import combinations
from typing import Any

from .conditions import condition_comparison, condition_completeness, normalize_conditions
from .ledger import EvidenceLedger
from .models import EvidenceState, ResearchTask


class StateEvaluator:
    """计算检索覆盖、核验覆盖、条件适配、冲突暴露和人工复核状态。"""

    def evaluate(
        self, task: ResearchTask, ledger: EvidenceLedger, remaining_calls: int, remaining_rounds: int
    ) -> EvidenceState:
        ledger.refresh_status()
        claims = list(ledger.claims.values())
        evidence = list(ledger.evidence.values())
        verified_evidence = [e for e in evidence if e.verification_status == "verified"]
        unverified_count = sum(1 for e in evidence if e.verification_status == "unverified")
        rejected_count = sum(1 for e in evidence if e.verification_status == "rejected")

        def weighted_coverage(items: list[Any]) -> float:
            if not claims:
                return 0.0
            total_w = sum(max(0.1, c.importance) for c in claims)
            covered = {e.claim_id for e in items}
            covered_w = sum(max(0.1, c.importance) for c in claims if c.claim_id in covered)
            return covered_w / total_w if total_w else 0.0

        coverage = weighted_coverage(evidence)
        verified_coverage = weighted_coverage(verified_evidence)

        def quality(items: list[Any]) -> float:
            values = []
            for item in items:
                dimensions = [
                    v
                    for v in (
                        item.source_quality,
                        item.method_quality,
                        item.directness,
                        item.traceability,
                    )
                    if v is not None
                ]
                if dimensions:
                    values.append(sum(dimensions) / len(dimensions))
            return sum(values) / len(values) if values else 0.0

        evidence_quality = quality(evidence)
        verified_quality = quality(verified_evidence)
        support = [e for e in evidence if e.stance == "support"]
        counter = [e for e in evidence if e.stance == "counter"]

        cross_stance_pairs = 0
        comparable_conflict_pairs = 0
        for left, right in combinations(evidence, 2):
            if left.claim_id != right.claim_id or {left.stance, right.stance} != {"support", "counter"}:
                continue
            cross_stance_pairs += 1
            if condition_comparison(left.conditions, right.conditions)["comparable"]:
                comparable_conflict_pairs += 1
        contradiction = (comparable_conflict_pairs / cross_stance_pairs) if cross_stance_pairs else None

        completeness, match = condition_completeness(task.task_context, evidence)
        independent = ledger.independent_study_count()
        sensitivity = _sensitivity(task)
        conflict_risk = (contradiction or 0.0) * 0.25
        condition_risk = (1.0 - completeness) * 0.20
        match_risk = (1.0 - match) * 0.15 if match is not None else 0.10
        risk = min(
            1.0,
            max(
                0.0,
                sensitivity * (0.32 * (1 - verified_coverage) + 0.20 * (1 - verified_quality))
                + conflict_risk
                + condition_risk
                + match_risk,
            ),
        )
        uncertainty = min(
            1.0,
            max(
                0.0,
                0.35 * (1 - verified_coverage)
                + 0.25 * (1 - verified_quality)
                + 0.20 * (1 - completeness)
                + 0.20 * (contradiction or 0.0),
            ),
        )

        unresolved = sum(
            1
            for claim in claims
            if claim.importance >= 0.8
            and not any(e.verification_status == "verified" for e in ledger.by_claim(claim.claim_id))
        )
        resolved_statuses = {"supported", "refuted", "mixed", "conditional"}
        resolution_rate = (
            (sum(1 for c in claims if c.status in resolved_statuses) / len(claims)) if claims else 0.0
        )

        mismatch_count = 0
        for item in evidence:
            comparison = condition_comparison(task.task_context, item.conditions)
            mismatch_count += len(comparison["mismatches"])

        human_review = any(bool(x.get("requires_human_review")) for x in ledger.conflict_notes)
        human_review = human_review or any(
            str(f.get("severity", "")).lower() in {"high", "critical"}
            for audit in ledger.method_audits
            for f in audit.get("findings", [])
            if isinstance(f, dict)
        )
        human_review = human_review or any(
            str(f.get("severity", "")).lower() in {"high", "critical"}
            or str(f.get("status", "")).lower() in {"mismatch", "fail", "failed"}
            for audit in ledger.dataset_audits
            for f in audit.get("findings", [])
            if isinstance(f, dict)
        )

        # Claim Evidence Debt：将缺证据、未核验、条件缺口和未解释冲突拆到论断级。
        task_conditions = normalize_conditions(task.task_context)
        claim_debt: dict[str, float] = {}
        claim_debt_breakdown: dict[str, dict[str, float]] = {}
        resolved_conflict_claims = {str(x.get("claim_id")) for x in ledger.conflict_notes}
        for claim in claims:
            claim_items = ledger.by_claim(claim.claim_id)
            active_items = [e for e in claim_items if e.verification_status != "rejected"]
            claim_verified = [e for e in claim_items if e.verification_status == "verified"]
            evidence_gap = 1.0 if not active_items else 0.0
            verification_gap = (1.0 - len(claim_verified) / len(active_items)) if active_items else 1.0
            if task_conditions:
                observed = set()
                for item in claim_items:
                    observed.update(set(normalize_conditions(item.conditions)) & set(task_conditions))
                condition_gap = 1.0 - (len(observed) / len(task_conditions))
            else:
                condition_gap = 0.0
            claim_support = any(e.stance == "support" for e in claim_items)
            claim_counter = any(e.stance == "counter" for e in claim_items)
            conflict_gap = (
                1.0
                if claim_support and claim_counter and claim.claim_id not in resolved_conflict_claims
                else 0.0
            )
            counter_gap = 1.0 if claim_support and not claim_counter else 0.0
            method_gap = (
                1.0
                if claim.claim_type.lower()
                in {"methodological", "method", "reproducibility", "risk", "cost"}
                else 0.0
            )
            debt = (
                0.30 * evidence_gap
                + 0.30 * verification_gap
                + 0.20 * condition_gap
                + 0.20 * conflict_gap
            )
            claim_debt[claim.claim_id] = round(debt * max(0.1, claim.importance), 4)
            claim_debt_breakdown[claim.claim_id] = {
                "importance": round(max(0.1, claim.importance), 4),
                "evidence_gap": round(evidence_gap, 4),
                "verification_gap": round(verification_gap, 4),
                "condition_gap": round(condition_gap, 4),
                "counter_gap": round(counter_gap, 4),
                "conflict_gap": round(conflict_gap, 4),
                "method_gap": round(method_gap, 4),
                "debt": claim_debt[claim.claim_id],
            }

        return EvidenceState(
            evidence_coverage=round(coverage, 4),
            evidence_quality=round(evidence_quality, 4),
            contradiction_level=None if contradiction is None else round(contradiction, 4),
            condition_completeness=round(completeness, 4),
            condition_match=None if match is None else round(match, 4),
            decision_risk=round(risk, 4),
            uncertainty=round(uncertainty, 4),
            remaining_calls=remaining_calls,
            remaining_rounds=remaining_rounds,
            evidence_count=len(evidence),
            independent_studies=independent,
            support_count=len(support),
            counter_count=len(counter),
            unresolved_high_risk=unresolved,
            verified_evidence_count=len(verified_evidence),
            verified_evidence_coverage=round(verified_coverage, 4),
            verified_evidence_quality=round(verified_quality, 4),
            unverified_evidence_count=unverified_count,
            rejected_evidence_count=rejected_count,
            claim_resolution_rate=round(resolution_rate, 4),
            condition_mismatch_count=mismatch_count,
            human_review_required=human_review,
            claim_evidence_debt=claim_debt,
            claim_debt_breakdown=claim_debt_breakdown,
        )


def _sensitivity(task: ResearchTask) -> float:
    val = str(task.constraints.get("decision_sensitivity", "medium")).lower()
    return {"low": 0.65, "medium": 0.85, "high": 1.0, "critical": 1.0}.get(val, 0.85)
