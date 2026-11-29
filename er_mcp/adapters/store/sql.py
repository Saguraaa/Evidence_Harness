from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.pool import StaticPool

from er_mcp.domain.models import ResearchTask

from .migrations import cases, events, metadata

QUEUE_TIMEOUT_S = 60


class SqlCaseStore:
    def __init__(self, url: str) -> None:
        config = make_url(url)
        sqlite = config.get_backend_name() == "sqlite"
        memory = sqlite and config.database in (None, "", ":memory:")
        if sqlite and not memory and config.database:
            Path(config.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            config,
            **(
                {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}} if memory else {}
            ),
        )
        self.lock = None
        if sqlite:
            from threading import RLock

            self.lock = RLock()

            @event.listens_for(self.engine, "connect")
            def configure(db: Any, _: Any) -> None:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA journal_mode=WAL")

        metadata.create_all(self.engine)

    def close(self) -> None:
        self.engine.dispose()

    def create(self, task: ResearchTask, run_token: str | None, *, now: float) -> str:
        from contextlib import nullcontext

        with self.lock or nullcontext(), self.engine.begin() as db:
            db.execute(
                insert(cases).values(
                    case_id=task.case_id,
                    status="queued",
                    task=task.to_dict(),
                    run_token=run_token,
                    revision=1,
                    seq=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._event(db, task.case_id, 1, 1, "case.queued", {"status": "queued"}, now)
        return task.case_id

    def claim(self, case_id: str, owner: str, *, now: float, expires_at: float) -> bool:
        where = (cases.c.status == "queued", cases.c.created_at >= now - QUEUE_TIMEOUT_S)
        return self._change(
            case_id,
            where,
            {"status": "running", "lease_owner": owner, "lease_expires_at": expires_at},
            now,
            ("case.started", {"status": "running"}),
        )

    def renew_lease(self, case_id: str, owner: str, *, now: float, expires_at: float) -> bool:
        return self._change(
            case_id, self._lease(owner, now), {"lease_expires_at": expires_at}, now, None
        )

    def save_partial(self, case_id: str, owner: str, partial: dict[str, Any], *, now: float) -> bool:
        return self._change(case_id, self._lease(owner, now), {"partial": partial}, now, None)

    def append_event(
        self,
        case_id: str,
        owner: str,
        kind: str,
        data: dict[str, Any],
        *,
        now: float,
        partial: dict[str, Any] | None = None,
    ) -> bool:
        columns = {"partial": partial} if partial is not None else {}
        return self._change(case_id, self._lease(owner, now), columns, now, (kind, data))

    def save_result(
        self, case_id: str, owner: str, report: dict[str, Any], *, now: float, status: str = "completed"
    ) -> bool:
        finished = {"status": status, "stop_reason": report.get("stop_reason")}
        if status == "failed" and "error" in report:
            finished["error"] = report["error"]
        return self._change(
            case_id,
            self._lease(owner, now),
            {"status": status, "result": report, "lease_owner": None, "lease_expires_at": None},
            now,
            ("case.finished", finished),
        )

    def expire_stale(self, *, now: float) -> int:
        from contextlib import nullcontext

        count = 0
        for stale, reason in (
            ((cases.c.status == "running", cases.c.lease_expires_at <= now), "LEASE_EXPIRED"),
            ((cases.c.status == "queued", cases.c.created_at < now - QUEUE_TIMEOUT_S), "QUEUE_TIMEOUT"),
        ):
            with self.lock or nullcontext(), self.engine.connect() as db:
                ids = list(db.scalars(select(cases.c.case_id).where(*stale)))
            count += sum(
                self._change(
                    cid,
                    stale,
                    {"status": "interrupted", "lease_owner": None, "lease_expires_at": None},
                    now,
                    ("case.finished", {"status": "interrupted", "stop_reason": reason}),
                )
                for cid in ids
            )
        return count

    def get(self, case_id: str) -> dict[str, Any] | None:
        from contextlib import nullcontext

        with self.lock or nullcontext(), self.engine.connect() as db:
            row = db.execute(select(cases).where(cases.c.case_id == case_id)).mappings().one_or_none()
            return dict(row) if row is not None else None

    def events(self, case_id: str, after_seq: int, limit: int) -> list[dict[str, Any]]:
        from contextlib import nullcontext

        with self.lock or nullcontext(), self.engine.connect() as db:
            rows = db.execute(
                select(events)
                .where(events.c.case_id == case_id, events.c.seq > after_seq)
                .order_by(events.c.seq)
                .limit(limit)
            ).mappings()
            return [dict(row) for row in rows]

    @staticmethod
    def _lease(owner: str, now: float) -> tuple[Any, ...]:
        return cases.c.status == "running", cases.c.lease_owner == owner, cases.c.lease_expires_at > now

    def _change(
        self,
        case_id: str,
        where: tuple[Any, ...],
        columns: dict[str, Any],
        now: float,
        emitted: tuple[str, dict[str, Any]] | None,
    ) -> bool:
        from contextlib import nullcontext

        with self.lock or nullcontext(), self.engine.begin() as db:
            if emitted:
                columns = {**columns, "seq": cases.c.seq + 1}
            outcome = db.execute(
                update(cases).where(cases.c.case_id == case_id, *where).values(**columns, updated_at=now)
            )
            if outcome.rowcount != 1:
                return False
            if emitted:
                seq, revision = db.execute(
                    select(cases.c.seq, cases.c.revision).where(cases.c.case_id == case_id)
                ).one()
                self._event(db, case_id, seq, revision, emitted[0], emitted[1], now)
        return True

    @staticmethod
    def _event(
        db: Connection,
        case_id: str,
        seq: int,
        revision: int,
        kind: str,
        data: dict[str, Any],
        now: float,
    ) -> None:
        db.execute(
            insert(events).values(
                case_id=case_id, seq=seq, revision=revision, type=kind, data=data, ts_ms=int(now * 1000)
            )
        )
