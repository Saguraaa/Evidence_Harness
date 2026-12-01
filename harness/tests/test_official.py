import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from agentarts_client.sse import frames
from contracts import (
    CaseSnapshot,
    ErrorCode,
    Event,
    EventType,
    ResumeAnswer,
    ResumeRequest,
    Span,
    StateVector,
    Step,
)
from fakes.fake_agent01 import create_app
from harness.adapters.native.folder_picker import FixedFolderPicker
from harness.adapters.sqlite.repos import SQLiteRepo
from harness.container import Container
from harness.ports import DomainError
from harness.services.span_builder import case_spans
from harness.settings import Settings
from harness.tests.fixtures import invoke_chat_official as official

S, R = "s1", "r1"


class Script:
    """An Agent01 that replays prepared official events, one list per stream() call."""

    def __init__(self, *turns: list[official.Event]) -> None:
        self.turns = list(turns)
        self.bodies: list[dict[str, Any]] = []

    async def stream(
        self, session: str, user: str, body: dict[str, Any]
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        self.bodies.append(body)
        for ev in self.turns.pop(0):
            yield official.name_of(ev), ev


async def container(agent: Script, tmp_path: Path) -> tuple[Container, str]:
    c = Container(
        Settings(harness_data_dir=tmp_path),
        repo=SQLiteRepo(":memory:"),
        agent=agent,
        picker=FixedFolderPicker(tmp_path),
    )
    await c.initialize()
    work = await c.workspaces.pick()
    assert work
    return c, (await c.workspaces.create(work["task_id"], "研究"))["id"]


async def play(agent: Script, tmp_path: Path) -> tuple[Container, str, str]:
    c, cv = await container(agent, tmp_path)
    run = await c.runs.start(cv, "question")
    await c.runs.tasks[run["run_id"]]
    return c, cv, run["run_id"]


def of_type(events: list[Event], kind: EventType) -> list[Event]:
    return [e for e in events if e.type == kind]


def span_of(ev: Event) -> Span:
    return Span.model_validate(ev.data["span"])


def test_official_frames_become_tool_and_model_spans(tmp_path: Path) -> None:
    async def test() -> None:
        agent = Script(
            [
                official.processing_status(S, R, True),
                official.tool_call(S, R, "get_evidence_detail", "t1", {"evidence_id": "E-1"}),
                official.tool_result(S, R, "get_evidence_detail", "t1", '{"title":"x"}'),
                official.usage_metadata(S, R, "model-x", 1200, 10, 5),
                official.delta(S, R, "答案"),
                *official.closing_frames(S, R),
            ]
        )
        c, cv, run_id = await play(agent, tmp_path)
        events = [e for e in await c.repo.events(conversation=cv) if e.run_id == run_id]
        (call, done) = of_type(events, EventType.TOOL_CALL), of_type(events, EventType.TOOL_RESULT)
        assert call[0].span_id == done[0].span_id
        tool = span_of(done[0])
        assert (tool.label, tool.status, tool.data["input"], tool.data["output"]) == (
            "get_evidence_detail",
            "ok",
            {"evidence_id": "E-1"},
            '{"title":"x"}',
        )
        model = span_of(of_type(events, EventType.USAGE)[0])
        assert model.label == "model-x" and model.ended_at is not None
        assert model.ended_at - model.started_at == 1200
        assert (await c.runs.row(run_id))["status"] == "completed"

    asyncio.run(test())


def test_error_event_text_is_the_error_field(tmp_path: Path) -> None:
    async def test() -> None:
        c, cv, run_id = await play(Script([official.error(S, R, "上游模型不可用")]), tmp_path)
        run = await c.runs.row(run_id)
        assert run["status"] == "error" and run["interrupted_reason"] == "上游模型不可用"
        assert of_type(await c.repo.events(conversation=cv), EventType.ERROR)[0].status == "error"

    asyncio.run(test())


def test_tool_event_without_tool_call_id_is_an_error_event(tmp_path: Path) -> None:
    async def test() -> None:
        orphan = official.tool_result(S, R, "read_file", "t9", "{}")
        del orphan["tool_call_id"]
        agent = Script(
            [
                official.tool_call(S, R, "read_file", "t1", {}),
                orphan,
                *official.closing_frames(S, R, "完成", "append"),
            ]
        )
        c, cv, run_id = await play(agent, tmp_path)
        events = [e for e in await c.repo.events(conversation=cv) if e.run_id == run_id]
        (bad,) = of_type(events, EventType.TOOL_RESULT)
        assert bad.status == "error" and "tool_call_id" in bad.data["error"] and bad.span_id is None
        # The legitimate call was never paired with the orphan result, so it ends interrupted with the run.
        (closed,) = [
            Span.model_validate(x) for x in of_type(events, EventType.FINISHED)[0].data["closed_spans"]
        ]
        assert closed.label == "read_file" and closed.status == "interrupted"

    asyncio.run(test())


def test_missing_required_field_fails_the_run(tmp_path: Path) -> None:
    async def test() -> None:
        broken = official.delta(S, R, "x")
        del broken["content"]
        c, _, run_id = await play(Script([broken]), tmp_path)
        run = await c.runs.row(run_id)
        assert run["status"] == "error" and "content" in run["interrupted_reason"]

    asyncio.run(test())


def test_concurrent_same_name_tool_calls_stay_separate(tmp_path: Path) -> None:
    async def test() -> None:
        agent = Script(
            [
                official.tool_call(S, R, "read_file", "a", {"path": "1"}),
                official.tool_call(S, R, "read_file", "b", {"path": "2"}),
                official.tool_result(S, R, "read_file", "b", "second"),
                official.tool_result(S, R, "read_file", "a", "first"),
                *official.closing_frames(S, R, "完成", "append"),
            ]
        )
        c, cv, run_id = await play(agent, tmp_path)
        events = [e for e in await c.repo.events(conversation=cv) if e.run_id == run_id]
        spans = [span_of(e) for e in of_type(events, EventType.TOOL_RESULT)]
        assert len({s.id for s in spans}) == 2
        assert {s.data["input"]["path"]: s.data["output"] for s in spans} == {
            "1": "first",
            "2": "second",
        }
        assert all(s.status == "ok" and s.ended_at is not None for s in spans)

    asyncio.run(test())


def test_truncated_final_keeps_full_delta_text(tmp_path: Path) -> None:
    async def test() -> None:
        full = "长" * 3000
        parts = [full[:2048], full[2048:]]
        agent = Script(
            [
                *(official.delta(S, R, p) for p in parts),
                *official.closing_frames(S, R, full, "patch_segment"),
            ]
        )
        c, _, run_id = await play(agent, tmp_path)
        (row,) = await c.repo.query(
            "SELECT content FROM messages WHERE run_id=? AND role='assistant'", (run_id,)
        )
        assert row["content"] == full

    asyncio.run(test())


@pytest.mark.parametrize(
    ("deltas", "mode", "content", "expected"),
    [
        ([], "append", "只有 final", "只有 final"),
        (["流式正文"], "append", "短", "流式正文短"),
        (["流式"], "replace_turn", "替换后的更长正文", "替换后的更长正文"),
        (["流式正文较长"], "replace_turn", "短", "短"),
    ],
)
def test_final_answer_rule(
    tmp_path: Path, deltas: list[str], mode: official.FinalMode, content: str, expected: str
) -> None:
    async def test() -> None:
        events = [official.delta(S, R, d) for d in deltas] + official.closing_frames(S, R, content, mode)
        c, _, run_id = await play(Script(events), tmp_path)
        (row,) = await c.repo.query(
            "SELECT content FROM messages WHERE run_id=? AND role='assistant'", (run_id,)
        )
        assert row["content"] == expected

    asyncio.run(test())


def test_unknown_and_secondary_events_do_not_crash(tmp_path: Path) -> None:
    async def test() -> None:
        unknown = {"event_type": "chat.brand_new", "session_id": S, "request_id": R}
        agent = Script(
            [*official.all_events(S, R)[3:], unknown, *official.closing_frames(S, R, "完成", "append")]
        )
        # ask/paused/error would pause or abort the run; every other official event must be absorbed.
        agent.turns[0] = [
            e
            for e in agent.turns[0]
            if e.get("event_type")
            not in {"chat.error", "chat.ask_user_question", "chat.invocation_paused"}
        ]
        c, cv, run_id = await play(agent, tmp_path)
        events = [e for e in await c.repo.events(conversation=cv) if e.run_id == run_id]
        kinds = {e.type for e in events}
        assert {
            EventType.USAGE_SUMMARY,
            EventType.CONTEXT_USAGE,
            EventType.REASONING,
            EventType.INTERRUPT_RESULT,
            EventType.KEEPALIVE,
            EventType.UNKNOWN,
        } <= kinds
        assert (await c.runs.row(run_id))["status"] == "completed"

    asyncio.run(test())


def test_resume_body_and_source_check(tmp_path: Path) -> None:
    async def test() -> None:
        question = official.question(
            "允许吗？", "权限", [official.option("允许"), official.option("拒绝")]
        )
        agent = Script(
            [
                official.ask_user_question(S, R, [question], "permission_interrupt"),
                official.invocation_paused(S, R),
            ],
            official.closing_frames(S, R, "继续完成", "append"),
        )
        c, cv = await container(agent, tmp_path)
        run_id = (await c.runs.start(cv, "question"))["run_id"]
        async with asyncio.timeout(5):
            while (await c.runs.row(run_id))["status"] != "waiting":
                await asyncio.sleep(0.01)
        wrong = ResumeRequest(
            request_id=R,
            status="answered",
            source="ask_user_interrupt",
            answers=[ResumeAnswer(selected_options=["允许"])],
        )
        with pytest.raises(DomainError) as info:
            await c.runs.resume(run_id, wrong)
        assert info.value.code == ErrorCode.BAD_REQUEST
        await c.runs.resume(run_id, wrong.model_copy(update={"source": "permission_interrupt"}))
        await c.runs.tasks[run_id]
        assert agent.bodies[1] == {
            "request_id": R,
            "status": "answered",
            "source": "permission_interrupt",
            "answers": [{"selected_options": ["允许"]}],
        }
        assert (await c.runs.row(run_id))["status"] == "completed"

    asyncio.run(test())


def test_resume_request_dumps_the_official_body() -> None:
    reply = ResumeRequest(
        request_id="r1",
        status="answered",
        source="ask_user_interrupt",
        answers=[ResumeAnswer(selected_options=["A", "B"], custom_input="补充")],
    )
    assert reply.model_dump(exclude={"contract_version"}, exclude_none=True) == {
        "request_id": "r1",
        "status": "answered",
        "source": "ask_user_interrupt",
        "answers": [{"selected_options": ["A", "B"], "custom_input": "补充"}],
    }
    skipped = ResumeRequest(request_id="r1", status="skipped", source="confirm_interrupt", answers=[])
    assert skipped.model_dump(exclude={"contract_version"}, exclude_none=True)["answers"] == []
    with pytest.raises(ValidationError):
        ResumeRequest(request_id="r1", status="answered", source="confirm_interrupt", answers=[])
    with pytest.raises(ValidationError):
        ResumeRequest.model_validate(
            {"request_id": "r1", "status": "success", "source": "x", "answers": {}}
        )


T0 = int(datetime(2026, 11, 26, tzinfo=UTC).timestamp() * 1000)


def snapshot(at: int) -> CaseSnapshot:
    """Two steps: [at-300, at] and [at+100, at+400]; so the whole range is 700 ms long."""

    def step(n: int, end: int, latency: float) -> Step:
        return Step(
            step=n,
            timestamp=datetime.fromtimestamp(end / 1000, UTC),
            latency_ms=latency,
            action="VERIFY_EVIDENCE",
            success=True,
            state_before=StateVector(),
            state_after=StateVector(),
        )

    return CaseSnapshot(
        case_id="ER-0123456789",
        scenario="technical_review",
        trace=[step(1, at, 300), step(2, at + 400, 300)],
        state=StateVector(),
        claims=[],
        evidence=[],
        conflicts=[],
        evidence_ids_used=[],
        budget={},
    )


def anchor(length: int = 1000) -> Span:
    return Span(
        id="sp_a",
        kind="tool",
        label="bash",
        started_at=T0,
        ended_at=T0 + length,
        status="ok",
    )


@pytest.mark.parametrize("skew", [5000, -5000])
def test_clock_skew_is_corrected_into_the_anchor(skew: int) -> None:
    case, steps = case_spans(snapshot(T0 + 500 + skew), "sp_root", anchor(), None, False, T0)
    assert all(s.started_at >= T0 and s.ended_at is not None and s.ended_at <= T0 + 1000 for s in steps)
    assert steps[-1].ended_at == T0 + 1000
    assert case.data["clock_offset_ms"] == 100 - skew
    assert {s.data["clock_offset_ms"] for s in steps} == {case.data["clock_offset_ms"]}


def test_steps_that_fit_are_not_shifted() -> None:
    case, steps = case_spans(snapshot(T0 + 400), "sp_root", anchor(), None, False, T0)
    assert case.data["clock_offset_ms"] == 0 and steps[0].started_at == T0 + 100


def test_steps_longer_than_the_anchor_align_to_its_start() -> None:
    case, steps = case_spans(snapshot(T0 + 9000), "sp_root", anchor(400), None, False, T0)
    assert steps[0].started_at == T0 and case.data["clock_offset_ms"] != 0


def test_no_anchor_end_means_no_shift() -> None:
    open_anchor = anchor().model_copy(update={"ended_at": None})
    case, _ = case_spans(snapshot(T0 + 9000), "sp_root", open_anchor, None, False, T0)
    assert case.data["clock_offset_ms"] == 0


async def lines(*values: str) -> AsyncIterator[str]:
    for value in values:
        yield value


async def parse(*values: str) -> list[tuple[str, dict[str, Any]]]:
    return [x async for x in frames(lines(*values))]


def test_sse_parser_reads_official_frames_and_ignores_comments() -> None:
    event = official.delta(S, R, "你好")
    text = official.frame_of(event).split("\n")
    result = asyncio.run(parse(": keepalive", *text))
    assert result == [("chat.delta", event)]


def test_sse_event_name_falls_back_to_event_type_only() -> None:
    data = json.dumps(official.delta(S, R, "x"))
    assert asyncio.run(parse(f"data: {data}", ""))[0][0] == "chat.delta"


def test_sse_parser_rejects_frame_without_event_name() -> None:
    with pytest.raises(DomainError, match="事件名"):
        asyncio.run(parse('data: {"content": "x"}', ""))


def test_sse_parser_rejects_non_json_data() -> None:
    with pytest.raises(DomainError, match="不是 JSON"):
        asyncio.run(parse("event: chat.delta", "data: plain text", ""))


def test_every_official_event_roundtrips_through_the_parser() -> None:
    sample = official.all_events(S, R)
    text = "".join(official.frame_of(e) for e in sample).split("\n")
    result = asyncio.run(parse(*text))
    assert [name for name, _ in result] == [official.name_of(e) for e in sample]
    assert [payload for _, payload in result] == sample


def fake_client() -> Callable[[], httpx.AsyncClient]:
    app = create_app(Settings())
    return lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fake")


def test_fake_agent_rejects_bad_headers_and_bodies() -> None:
    async def test() -> None:
        async with fake_client()() as http:
            url, good = "/v1/chat/completions", {"X-Hw-Agentarts-Session-Id": "ER-abc"}
            assert (await http.post(url, json={"query": "q"})).status_code == 400
            assert (
                await http.post(url, json={"query": "q"}, headers={"X-Hw-Agentarts-Session-Id": "a b"})
            ).status_code == 400
            assert (
                await http.post(
                    url, json={"query": "q"}, headers={**good, "X-Hw-Agentgateway-User-Id": "x y"}
                )
            ).status_code == 400
            assert (
                await http.post(url, json={"query": "q", "legacy": 1}, headers=good)
            ).status_code == 400
            resume = {
                "request_id": "r",
                "status": "answered",
                "source": "ask_user_interrupt",
                "answers": [],
            }
            assert (await http.post(url, json=resume, headers=good)).status_code == 400
            old = {"request_id": "r", "status": "success", "source": "ask_user_question", "answers": {}}
            assert (await http.post(url, json=old, headers=good)).status_code == 400

    asyncio.run(test())


def test_fake_agent_validates_selected_options_against_the_question() -> None:
    async def test() -> None:
        async with fake_client()() as http:
            url = "/v1/chat/completions"
            headers = {"X-Hw-Agentarts-Session-Id": "ER-abc", "X-Hw-Agentgateway-User-Id": "u"}
            asked = await http.post(url, json={"query": "q #permission"}, headers=headers)
            asked.raise_for_status()
            frame = next(x for x in asked.text.split("\n\n") if "chat.ask_user_question" in x)
            data = json.loads(frame.split("data: ", 1)[1])
            assert (
                data["source"] == "permission_interrupt"
                and data["event_type"] == "chat.ask_user_question"
            )
            bad = {
                "request_id": data["request_id"],
                "status": "answered",
                "source": "permission_interrupt",
                "answers": [{"selected_options": ["随便"]}],
            }
            assert (await http.post(url, json=bad, headers=headers)).status_code == 400
            wrong_source = {
                **bad,
                "source": "confirm_interrupt",
                "answers": [{"selected_options": ["允许"]}],
            }
            assert (await http.post(url, json=wrong_source, headers=headers)).status_code == 400
            skipped = {**bad, "status": "skipped", "answers": []}
            refused = await http.post(url, json=skipped, headers=headers)
            assert refused.status_code == 200 and "chat.error" in refused.text

    asyncio.run(test())


def test_delta_builder_never_exceeds_the_documented_limit() -> None:
    assert len(official.delta(S, R, "x" * 5000)["content"]) == official.DELTA_MAX
    assert len(official.tool_result(S, R, "t", "i", "x" * 9000)["result"]) == official.RESULT_MAX


def test_live_final_marker_preserves_answer(tmp_path: Path) -> None:
    async def test() -> None:
        agent = Script([official.delta(S, R, "hello"), *official.closing_frames(S, R)])
        c, _, run_id = await play(agent, tmp_path)
        assert (await c.runs.row(run_id))["status"] == "completed"
        (row,) = await c.repo.query(
            "SELECT content FROM messages WHERE run_id=? AND role='assistant'", (run_id,)
        )
        assert row["content"] == "hello"

    asyncio.run(test())


def test_fake_agent_sends_sse_comments_while_waiting_for_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def slow_skill(_url: str, _argv: list[str]) -> str:
        await asyncio.sleep(0.06)
        return '{"case_id":"ER-TEST","runtime_session_id":"erc-fixture","mcp_session_id":"m1"}\n{"status":"running"}\n'

    monkeypatch.setattr("fakes.fake_agent01.mcp", slow_skill)
    monkeypatch.setattr("fakes.fake_agent01.HEARTBEAT_INTERVAL_S", 0.01)

    async def test() -> None:
        app = create_app(Settings(fake_mode="normal"))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                headers={"X-Hw-Agentarts-Session-Id": S},
                json={"query": "research question"},
            )
        text = response.raise_for_status().text
        call, after_call = text.split("event: chat.tool_call\n", 1)
        before_result, result = after_call.split("event: chat.tool_result\n", 1)
        assert ": keepalive\n\n" in before_result
        assert ": keepalive" not in call + result

        async def lines() -> AsyncIterator[str]:
            for line in text.splitlines():
                yield line

        names = [name async for name, _ in frames(lines())]
        assert names.count("chat.tool_result") == 1
        assert names.count("chat.final") == 2

    asyncio.run(test())
