from pathlib import Path

from er_mcp.adapters.store.sql import SqlCaseStore
from er_mcp.domain.models import ResearchTask


def test_crud_events_and_expired_lease(tmp_path: Path) -> None:
    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    try:
        task = ResearchTask.from_dict({"question": "q"})
        cid = store.create(task, "opaque", now=1)
        assert store.get("missing") is None
        row = store.get(cid)
        assert row is not None and row["run_token"] == "opaque"
        assert store.claim(cid, "worker", now=2, expires_at=32)
        assert not store.claim(cid, "other", now=2, expires_at=32)
        store.append_event(cid, "worker", "step.started", {"step": 1}, now=3)
        store.save_partial(cid, "worker", {"step": 1}, now=3)
        row = store.get(cid)
        assert row is not None and row["partial"] == {"step": 1}
        assert store.renew_lease(cid, "worker", now=12, expires_at=42)
        assert store.expire_stale(now=41) == 0
        assert store.expire_stale(now=42) == 1
        assert not store.save_result(cid, "worker", {"late": True}, now=43)
        row = store.get(cid)
        assert row is not None and row["status"] == "interrupted"
        events = store.events(cid, 1, 10)
        assert [x["seq"] for x in events] == [2, 3, 4]
        assert [x["type"] for x in events] == ["case.started", "step.started", "case.finished"]
        assert all(x["case_id"] == cid and x["revision"] == 1 for x in events)
    finally:
        store.close()


def test_unclaimed_case_expires_without_allowing_late_claim(tmp_path: Path) -> None:
    store = SqlCaseStore(f"sqlite:///{tmp_path / 'cases.db'}")
    try:
        cid = store.create(ResearchTask.from_dict({"question": "q"}), None, now=1)
        assert store.expire_stale(now=61) == 0
        assert not store.claim(cid, "late", now=61.1, expires_at=91.1)
        assert store.expire_stale(now=61.1) == 1
        assert store.get(cid)["status"] == "interrupted"
        assert store.events(cid, 1, 10)[0]["data"]["stop_reason"] == "QUEUE_TIMEOUT"
        assert store.expire_stale(now=62) == 0
    finally:
        store.close()
