import argparse
import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from contracts import EventType
from harness.adapters.native.folder_picker import FixedFolderPicker
from harness.app import create_app
from harness.container import Container
from harness.settings import Settings

LOG = logging.getLogger(__name__)


async def wait_view(http: httpx.AsyncClient, cv: str, rid: str, wanted: str) -> dict[str, Any]:
    async with asyncio.timeout(25):
        while True:
            response = await http.get(f"/api/conversations/{cv}")
            result = response.raise_for_status().json()
            selected = [e for e in result["events"] if e["run_id"] == rid]
            if any(e["type"] == wanted for e in selected):
                return {**result, "events": selected}
            if any(
                e["type"] in {"case.unreachable", "chat.error"} and wanted != EventType.ROTATED
                for e in selected
            ):
                errors = [e for e in selected if e["type"] in {"case.unreachable", "chat.error"}]
                if not all("session expired" in str(e["data"]) for e in errors):
                    raise AssertionError(errors)
            await asyncio.sleep(0.05)


def tool_spans(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e["data"]["span"] for e in events if e["type"] == EventType.TOOL_RESULT]


async def main(mcp: str, agent: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        sample = root / "实验室"
        sample.mkdir()
        settings = Settings(
            harness_mode="fake", harness_data_dir=root, fake_mcp_url=mcp, fake_agent01_url=agent
        )
        c = Container(settings, picker=FixedFolderPicker(sample))
        app = create_app(c)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
            ) as http,
        ):

            async def post(path: str, body: dict[str, Any]) -> Any:
                return (await http.post(f"/api{path}", json=body)).raise_for_status().json()

            ws = await post("/workspaces/pick", {})
            assert (await post("/workspaces/pick", {}))["task_id"] == ws["task_id"]
            task = ws["task_id"]
            a, b = [
                await post(f"/workspaces/{task}/conversations", {"title": title})
                for title in ("研究 A", "研究 B")
            ]
            cv_a, cv_b = a["id"], b["id"]

            async def send(cv: str, query: str) -> str:
                row = await post(f"/conversations/{cv}/runs", {"query": query})
                return row["run_id"]

            async def assert_case(cv: str, run: str, scenario: str, inferred: bool = False) -> str:
                view = await wait_view(http, cv, run, EventType.FETCHED)
                assert all(e["conversation_id"] == cv for e in view["events"])
                fetched = next(e["data"] for e in view["events"] if e["type"] == EventType.FETCHED)
                assert fetched["snapshot"]["scenario"] == scenario
                assert len(fetched["steps"]) == len(fetched["snapshot"]["trace"]) > 0
                assert all(s["queued_at"] is None for s in fetched["steps"])
                assert all("clock_offset_ms" in s["data"] for s in fetched["steps"])
                if inferred:
                    assert fetched["span"]["relation"] == "inferred"
                    assert not any(e["type"] == EventType.TOOL_CALL for e in view["events"])
                else:
                    # A wrapped preview still anchors the case and preserves its runtime route.
                    (route,) = await c.repo.query(
                        "SELECT runtime_session_id, detected_by FROM run_cases WHERE run_id=? AND case_id=?",
                        (run, fetched["snapshot"]["case_id"]),
                    )
                    assert route["detected_by"] == "tool_result" and route[
                        "runtime_session_id"
                    ].startswith("erc-")
                    assert fetched["span"]["relation"] == "observed"
                    anchor = next(s for s in tool_spans(view["events"]) if s["data"].get("case_tool"))
                    assert anchor["label"] == "bash"
                    assert fetched["span"]["parent_span_id"] == anchor["id"]
                graph = (await http.get(f"/api/runs/{run}/graph")).raise_for_status().json()
                assert len([n for n in graph["nodes"] if n["kind"] == "Excerpt"]) == len(
                    fetched["snapshot"]["evidence"]
                )
                ids = {n["id"] for n in graph["nodes"]}
                assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
                return fetched["snapshot"]["case_id"]

            async def settled(run: str) -> dict[str, Any]:
                async with asyncio.timeout(25):
                    while (row := await c.runs.row(run))["status"] in ("running", "waiting"):
                        await asyncio.sleep(0.05)
                return row

            async def resume(run: str, body: dict[str, Any]) -> httpx.Response:
                return await http.post(f"/api/runs/{run}/resume", json=body)

            hello = await send(cv_a, "你好")
            await wait_view(http, cv_a, hello, EventType.FINISHED)
            r1, r2 = await asyncio.gather(
                send(cv_a, "验证论文适用性 #scenario=paper_applicability"),
                send(cv_b, "比较复现优先级 #hide_tool_calls #scenario=reproduction_priority"),
            )
            case1, case2 = await asyncio.gather(
                assert_case(cv_a, r1, "paper_applicability"),
                assert_case(cv_b, r2, "reproduction_priority", inferred=True),
            )
            assert case1 != case2
            run_a = await c.runs.row(r1)
            assert (await c.runs.row(hello))["agent_session_id"] == run_a["agent_session_id"]

            ask = await send(cv_a, "技术评审 #ask_user #scenario=technical_review")
            view = await wait_view(http, cv_a, ask, EventType.ASK)
            packet = next(e["data"]["payload"] for e in view["events"] if e["type"] == EventType.ASK)
            assert packet["source"] == "ask_user_interrupt" and packet["event_type"] == EventType.ASK
            question = packet["questions"][0]
            assert {"question", "header", "multi_select", "options"} <= question.keys()
            answer = {
                "request_id": packet["request_id"],
                "status": "answered",
                "source": "ask_user_interrupt",
                "answers": [{"selected_options": [question["options"][0]["label"]]}],
            }
            assert (await resume(ask, answer)).status_code == 202
            await assert_case(cv_a, ask, "technical_review")

            # #parallel: three concurrent tool calls become three distinct, overlapping tool spans.
            parallel = await send(cv_a, "并行核查 #parallel #scenario=reproduction_priority")
            await assert_case(cv_a, parallel, "reproduction_priority")
            events = [e for e in await c.repo.events(conversation=cv_a) if e.run_id == parallel]
            dumped = [e.model_dump(mode="json") for e in events]
            spans = tool_spans(dumped)
            assert len(spans) == 3 and len({s["id"] for s in spans}) == 3
            assert {s["label"] for s in spans} == {
                "bash",
                "read_file",
            }
            assert all(s["status"] == "ok" and s["ended_at"] is not None for s in spans)
            assert all(
                x["started_at"] < y["ended_at"] for x in spans for y in spans if x["id"] != y["id"]
            )
            assert len([e for e in dumped if e["type"] == EventType.TOOL_CALL]) == 3

            # #permission: a permission_interrupt gates the tool call; 允许 continues, 拒绝 fails the run.
            permit = await send(cv_a, "权限审查 #permission #scenario=paper_conflict")
            view = await wait_view(http, cv_a, permit, EventType.ASK)
            packet = next(e["data"]["payload"] for e in view["events"] if e["type"] == EventType.ASK)
            assert packet["source"] == "permission_interrupt"
            assert [o["label"] for o in packet["questions"][0]["options"]] == ["允许", "拒绝"]
            assert not any(e["type"] == EventType.TOOL_CALL for e in view["events"])
            allow = {
                "request_id": packet["request_id"],
                "status": "answered",
                "source": "permission_interrupt",
                "answers": [{"selected_options": ["允许"]}],
            }
            assert (await resume(permit, {**allow, "source": "ask_user_interrupt"})).status_code == 400
            assert (await resume(permit, allow)).status_code == 202
            await assert_case(cv_a, permit, "paper_conflict")
            refused = await send(cv_a, "权限审查 #permission #scenario=paper_conflict")
            view = await wait_view(http, cv_a, refused, EventType.ASK)
            packet = next(e["data"]["payload"] for e in view["events"] if e["type"] == EventType.ASK)
            skip = {
                "request_id": packet["request_id"],
                "status": "skipped",
                "source": "permission_interrupt",
                "answers": [],
            }
            assert (await resume(refused, skip)).status_code == 202
            row = await settled(refused)
            assert row["status"] == "error" and "未允许" in row["interrupted_reason"]
            refused_events = [e for e in await c.repo.events(conversation=cv_a) if e.run_id == refused]
            assert not any(e.type == EventType.TOOL_CALL for e in refused_events)

            rotated = await send(cv_b, "解释冲突 #session_expired #scenario=paper_conflict")
            await wait_view(http, cv_b, rotated, EventType.ROTATED)
            await assert_case(cv_b, rotated, "paper_conflict")
            status = await c.runs.row(rotated)
            assert status["agent_session_id"] != (await c.runs.row(r2))["agent_session_id"]
            cursor = (await c.repo.events(conversation=cv_a))[0].id
            replay = await c.repo.events(since=cursor, conversation=cv_a)
            assert replay and all(x.id != cursor and x.conversation_id == cv_a for x in replay)
            assert (await http.get("/api/perf?group=scenario")).raise_for_status().json()
            assert (
                await http.get("/api/mode", headers={"Origin": "https://remote.example"})
            ).status_code == 403
            # Simulate the persisted state at the instant of a process crash: case detected and fetch not yet committed.
            recovery = await send(cv_a, "你好")
            await wait_view(http, cv_a, recovery, EventType.FINISHED)
            from harness.services.common import event

            row = await c.runs.row(recovery)
            await c.repo.emit(
                event(row, EventType.DETECTED, {"case_id": case1}),
                (
                    "INSERT INTO run_cases(run_id,case_id,detected_by,fetch_status,fetched_at) VALUES (?,?,'text','running',NULL)",
                    (recovery, case1),
                ),
            )
            await c.repo.write(
                ("UPDATE runs SET status='running',ended_at=NULL WHERE run_id=?", (recovery,))
            )
        restarted = create_app(Container(settings))
        async with (
            restarted.router.lifespan_context(restarted),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=restarted), base_url="http://127.0.0.1"
            ) as http,
        ):
            after = await wait_view(http, cv_a, recovery, EventType.FETCHED)
            assert any(
                e["type"] == EventType.INTERRUPTED and e["data"]["reason"] == "shutdown"
                for e in after["events"]
            )
    LOG.info(
        "Fake E2E: four cases, concurrency, hidden tools, parallel tools, permission, session rotation, resume, local replay and restart recovery passed."
    )


def local(value: str) -> str:
    if urlsplit(value).hostname != "127.0.0.1":
        raise argparse.ArgumentTypeError("只允许 127.0.0.1 上的本地 mock 服务")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run offline Fake E2E against local er_mcp/Fake servers"
    )
    parser.add_argument("--mcp", default="http://127.0.0.1:8765/mcp", type=local)
    parser.add_argument("--agent", default="http://127.0.0.1:8767/v1/chat/completions", type=local)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main(args.mcp, args.agent))
