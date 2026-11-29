from datetime import UTC, datetime
from threading import Lock
from time import monotonic, sleep, time
from typing import Any

from er_mcp.domain.models import ResearchTask
from er_mcp.ports import CaseStore

from .runner import CaseRunner

TERMINAL = {"completed", "failed", "interrupted"}
POLL_S = 0.5
EXPIRE_INTERVAL_S = 5.0


def iso(value: float) -> str:
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds")


class CaseService:
    def __init__(
        self, store: CaseStore, runner: CaseRunner, *, wait_max_s: float, run_sync_max_s: float
    ) -> None:
        self.store, self.runner = store, runner
        self.wait_max_s, self.run_sync_max_s = wait_max_s, run_sync_max_s
        self._expire_lock = Lock()
        self._last_expire = float("-inf")

    def start(self, task: dict[str, Any], run_token: str | None = None) -> dict[str, Any]:
        self._expire_stale()
        normalized = ResearchTask.from_dict(task)
        if not normalized.question:
            raise ValueError("question 不能为空")
        case_id = self.store.create(normalized, run_token, now=time())
        self.runner.submit(normalized)
        return {"case_id": case_id, "status": "queued"}

    def run_sync(self, task: dict[str, Any], run_token: str | None = None) -> dict[str, Any]:
        cid = self.start(task, run_token)["case_id"]
        row = self._wait(cid, self.run_sync_max_s, terminal_only=True)
        if row and row["status"] in TERMINAL:
            return row["result"] or {"case_id": cid, "status": row["status"]}
        return {"case_id": cid, "status": "running"}

    def wait(self, case_id: str, timeout_s: float) -> dict[str, Any]:
        row = self._wait(case_id, min(timeout_s, self.wait_max_s), terminal_only=False)
        if not row:
            return {"found": False, "case_id": case_id}
        return {
            "found": True,
            "case_id": case_id,
            "status": row["status"],
            "seq": row["seq"],
            **(row["partial"] or {"action": None, "state": None, "ledger_summary": None}),
        }

    def _wait(self, cid: str, duration: float, *, terminal_only: bool) -> dict[str, Any] | None:
        deadline = monotonic() + duration
        row = self._get(cid)
        initial = row["seq"] if row else None
        while row and row["status"] not in TERMINAL:
            remaining = deadline - monotonic()
            if remaining <= 0 or (not terminal_only and row["seq"] != initial):
                break
            sleep(min(POLL_S, remaining))
            row = self._get(cid)
        return row

    def _expire_stale(self) -> None:
        with self._expire_lock:
            now = monotonic()
            if now - self._last_expire < EXPIRE_INTERVAL_S:
                return
            self._last_expire = now
            self.store.expire_stale(now=time())

    def _get(self, case_id: str) -> dict[str, Any] | None:
        self._expire_stale()
        return self.store.get(case_id)

    def get_status(self, case_id: str) -> dict[str, Any]:
        row = self._get(case_id)
        if not row:
            return {"found": False, "case_id": case_id}
        return {
            "found": True,
            "case_id": case_id,
            "status": row["status"],
            "created_at": iso(row["created_at"]),
            "updated_at": iso(row["updated_at"]),
        }

    def get_result(self, case_id: str) -> dict[str, Any]:
        row = self._get(case_id)
        if not row:
            return {"found": False, "case_id": case_id}
        return {"found": True, "case_id": case_id, "status": row["status"], "result": row["result"]}

    def get_evidence(self, case_id: str, evidence_id: str) -> dict[str, Any]:
        report = self.get_result(case_id).get("result") or {}
        evidence = next(
            (
                row
                for row in report.get("evidence_ledger", {}).get("evidence", [])
                if row["evidence_id"] == evidence_id
            ),
            None,
        )
        return {"found": evidence is not None, "evidence": evidence}

    def get_trace(self, case_id: str) -> dict[str, Any]:
        report = self.get_result(case_id).get("result")
        if not report:
            return {"found": False, "case_id": case_id}
        return {
            "found": True,
            "case_id": case_id,
            "execution_trace": report.get("execution_trace", []),
            "routing_summary": report.get("routing_summary", {}),
        }

    def events(self, case_id: str, after_seq: int, limit: int) -> dict[str, Any]:
        row = self._get(case_id)
        return {
            "found": row is not None,
            "case_id": case_id,
            "events": self.store.events(case_id, after_seq, limit) if row else [],
        }
