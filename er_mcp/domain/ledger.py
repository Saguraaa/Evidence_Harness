from __future__ import annotations

import hashlib
from dataclasses import asdict
from typing import Any

from .models import Claim, Evidence


class EvidenceLedger:
    """论断级证据账本：维护来源、核验状态、论断状态和引用完整性。"""

    def __init__(self) -> None:
        self.claims: dict[str, Claim] = {}
        self.evidence: dict[str, Evidence] = {}
        self.conflict_notes: list[dict[str, Any]] = []
        self.method_audits: list[dict[str, Any]] = []
        self.dataset_audits: list[dict[str, Any]] = []
        self.verification: dict[str, Any] = {
            "verified_evidence_ids": [],
            "unverified_evidence_ids": [],
            "rejected_evidence_ids": [],
            "verified_count": 0,
        }
        self.validation_issues: list[str] = []

    def add_claims(self, claims: list[Claim]) -> None:
        for claim in claims:
            if claim.claim_id not in self.claims:
                claim.importance = max(0.1, min(1.0, float(claim.importance or 1.0)))
                self.claims[claim.claim_id] = claim

    def add_evidence(self, items: list[Evidence]) -> int:
        added = 0
        fingerprints = {self._fingerprint(e) for e in self.evidence.values()}
        for item in items:
            if not item.quote.strip() or not item.source_id.strip():
                self.validation_issues.append(
                    f"evidence {item.evidence_id} rejected: missing quote or source_id"
                )
                continue
            if self.claims and item.claim_id not in self.claims:
                self.validation_issues.append(
                    f"evidence {item.evidence_id} rejected: unknown claim_id {item.claim_id}"
                )
                continue
            if item.stance not in {"support", "counter", "conditional", "unknown"}:
                item.stance = "unknown"
            fp = self._fingerprint(item)
            if fp in fingerprints:
                continue
            if item.evidence_id in self.evidence:
                item.evidence_id = f"{item.evidence_id}-{len(self.evidence) + 1}"
            self.evidence[item.evidence_id] = item
            fingerprints.add(fp)
            added += 1
        self.refresh_status()
        return added

    @staticmethod
    def _fingerprint(item: Evidence) -> str:
        raw = f"{item.claim_id}|{item.source_id}|{item.quote.strip().lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def by_claim(self, claim_id: str) -> list[Evidence]:
        return [e for e in self.evidence.values() if e.claim_id == claim_id]

    def independent_study_count(self) -> int:
        return len({e.study_id or e.source_id for e in self.evidence.values()})

    def apply_verification(self, data: dict[str, Any]) -> None:
        notes = data.get("verification_notes", [])
        for note in notes:
            if not isinstance(note, dict):
                continue
            evidence = self.evidence.get(str(note.get("evidence_id")))
            if evidence is None:
                self.validation_issues.append(
                    f"verification references unknown evidence_id {note.get('evidence_id')}"
                )
                continue
            status = str(note.get("status", "unverified")).lower()
            evidence.verification_status = (
                status if status in {"verified", "unverified", "rejected"} else "unverified"
            )
            evidence.provenance["verification_note"] = str(note.get("note", ""))

        for evidence_id in data.get("verified_evidence_ids", []):
            evidence = self.evidence.get(str(evidence_id))
            if evidence is None:
                self.validation_issues.append(f"verified_evidence_ids contains unknown ID {evidence_id}")
            elif evidence.verification_status == "unverified":
                evidence.verification_status = "verified"
                evidence.provenance.setdefault("verification_note", "Agent marked evidence as verified")

        for evidence_id in data.get("rejected_evidence_ids", []):
            evidence = self.evidence.get(str(evidence_id))
            if evidence is None:
                self.validation_issues.append(f"rejected_evidence_ids contains unknown ID {evidence_id}")
            else:
                evidence.verification_status = "rejected"
        self.refresh_status()

    def refresh_status(self) -> None:
        for claim in self.claims.values():
            items = [e for e in self.by_claim(claim.claim_id) if e.verification_status == "verified"]
            stances = {e.stance for e in items}
            if not items:
                claim.status = "pending_verification" if self.by_claim(claim.claim_id) else "unassessed"
            elif "support" in stances and "counter" in stances:
                claim.status = "mixed"
            elif "support" in stances:
                claim.status = "supported"
            elif "counter" in stances:
                claim.status = "refuted"
            elif "conditional" in stances:
                claim.status = "conditional"
            else:
                claim.status = "verified_but_unclassified"

        verified = sorted(
            e.evidence_id for e in self.evidence.values() if e.verification_status == "verified"
        )
        unverified = sorted(
            e.evidence_id for e in self.evidence.values() if e.verification_status == "unverified"
        )
        rejected = sorted(
            e.evidence_id for e in self.evidence.values() if e.verification_status == "rejected"
        )
        self.verification = {
            "verified_evidence_ids": verified,
            "unverified_evidence_ids": unverified,
            "rejected_evidence_ids": rejected,
            "verified_count": len(verified),
            "unverified_count": len(unverified),
            "rejected_count": len(rejected),
        }

    def verified_evidence_ids(self) -> list[str]:
        return sorted(
            e.evidence_id for e in self.evidence.values() if e.verification_status == "verified"
        )

    def to_dict(self) -> dict[str, Any]:
        self.refresh_status()
        return {
            "claims": [asdict(c) for c in self.claims.values()],
            "evidence": [asdict(e) for e in self.evidence.values()],
            "conflict_notes": self.conflict_notes,
            "method_audits": self.method_audits,
            "dataset_audits": self.dataset_audits,
            "verification": self.verification,
            "validation_issues": self.validation_issues,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceLedger:
        ledger = cls()
        ledger.add_claims([Claim(**x) for x in data.get("claims", [])])
        ledger.add_evidence([Evidence(**x) for x in data.get("evidence", [])])
        ledger.conflict_notes = data.get("conflict_notes", [])
        ledger.method_audits = data.get("method_audits", [])
        ledger.dataset_audits = data.get("dataset_audits", [])
        ledger.verification = data.get("verification", ledger.verification)
        ledger.validation_issues.extend(data.get("validation_issues", []))
        ledger.refresh_status()
        return ledger
