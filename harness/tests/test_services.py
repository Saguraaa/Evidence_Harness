import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from contracts import CaseSnapshot, EventType, Graph, GraphNode, StateVector
from harness.adapters.native.folder_picker import FixedFolderPicker
from harness.adapters.sqlite.repos import SQLiteRepo
from harness.container import Container
from harness.services.case_fetch import CaseFetch
from harness.services.common import event
from harness.services.graph import merge, persist
from harness.settings import Settings
from harness.tests.fixtures import invoke_chat_official as official


class CaseFake:
    def __init__(self, *status: str | None) -> None:
        self.states = iter(status)
        self.status_calls = 0
        self.result_calls = 0

    async def status(
        self, case_id: str, mcp_session_id: str | None = None, runtime_session_id: str | None = None
    ) -> str | None:
        self.status_calls += 1
        return next(self.states)

    async def result(
        self, case_id: str, mcp_session_id: str | None = None, runtime_session_id: str | None = None
    ) -> CaseSnapshot:
        self.result_calls += 1
        return CaseSnapshot(
            case_id=case_id,
            scenario="technical_review",
            trace=[],
            state=StateVector(),
            claims=[],
            evidence=[],
            conflicts=[],
            evidence_ids_used=[],
            budget={},
        )


class Hello:
    async def stream(
        self, session: str, user: str, body: dict[str, Any]
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        for row in official.closing_frames(session, "req-test", "hello", "append"):
            yield official.name_of(row), row


def test_retry_and_replay(tmp_path: Path) -> None:
    async def test() -> None:
        cid = "ER-0123456789"
        missing = CaseFake(None, None, None, None)
        c = Container(
            Settings(harness_data_dir=tmp_path),
            repo=SQLiteRepo(":memory:"),
            agent=Hello(),
            cases=missing,
            picker=FixedFolderPicker(tmp_path),
        )
        await c.initialize()
        work = await c.workspaces.pick()
        assert work
        cv = await c.workspaces.create(work["task_id"], "研究")

        async def run_with(source: CaseFake) -> tuple[str, list[str]]:
            run = await c.runs.start(cv["id"], "question")
            rid = run["run_id"]
            await c.runs.tasks[rid]
            run = await c.runs.row(rid)
            ev = event(run, EventType.DETECTED, {"case_id": cid})
            await c.repo.emit(
                ev,
                (
                    "INSERT INTO run_cases(run_id,case_id,detected_by,fetch_status,fetched_at) VALUES (?,?,'text','pending',NULL)",
                    (rid, cid),
                ),
            )
            await CaseFetch(c.repo, source, 10, retry=(0, 0, 0), poll_s=0).fetch(run)
            events = c.observability.stream(ev.id)
            data = await anext(events)
            await events.aclose()
            assert data.startswith("id: ev_") and "event: update" in data
            return rid, [e.type for e in await c.repo.events(ev.id) if e.run_id == rid]

        _, status = await run_with(missing)
        assert (
            status == [EventType.UNREACHABLE] and missing.status_calls == 4 and missing.result_calls == 0
        )
        running = CaseFake("running", "running", "completed")
        _, status = await run_with(running)
        assert status == [EventType.FETCHED] and running.status_calls == 3 and running.result_calls == 1

    asyncio.run(test())


def test_equivalence_does_not_change_snapshot(tmp_path: Path) -> None:
    async def test() -> None:
        c = Container(
            Settings(harness_data_dir=tmp_path),
            repo=SQLiteRepo(":memory:"),
            agent=Hello(),
            picker=FixedFolderPicker(tmp_path),
        )
        await c.initialize()
        work = await c.workspaces.pick()
        assert work
        cv = await c.workspaces.create(work["task_id"], "研究")
        r = await c.runs.start(cv["id"], "hello")
        await c.runs.tasks[r["run_id"]]
        g = merge(
            [
                Graph(
                    nodes=[
                        GraphNode(
                            id="claim:1",
                            kind="Claim",
                            label="Sample size affects accuracy in this study",
                        ),
                        GraphNode(
                            id="claim:2",
                            kind="Claim",
                            label="Sample size affects accuracy in this experiment",
                        ),
                    ]
                )
            ]
        )
        assert len(g.edges) == 1 and g.edges[0].kind == "similar"
        await c.repo.write(*persist(await c.runs.row(r["run_id"]), g))
        original = (await c.graphs.snapshot(r["run_id"])).model_dump_json()
        result = await c.graphs.confirm(work["task_id"], "claim:1", "claim:2")
        assert len(result.nodes) == 1
        assert (await c.graphs.snapshot(r["run_id"])).model_dump_json() == original

    asyncio.run(test())
