import asyncio
import json
import re
import shlex
import sys
from collections.abc import AsyncIterator, Awaitable
from os import environ
from pathlib import Path
from time import monotonic
from typing import Any, Literal, Self
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from harness.ports import Row
from harness.settings import Settings
from harness.tests.fixtures import invoke_chat_official as official

SCENARIOS = ("paper_applicability", "reproduction_priority", "technical_review", "paper_conflict")
MODES = ("permission", "parallel", "ask_user", "hide_tool_calls", "session_expired", "normal")
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
USER_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
MODEL = "Fake Agent01"
HEARTBEAT_INTERVAL_S = 15.0
ALLOW, DENY = "允许", "拒绝"


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1)
    skills: list[str] | None = None
    project_dir: str | None = None
    files: list[Any] | None = None


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_options: list[str]
    custom_input: str | None = None


class ResumeBody(BaseModel):
    """ManagedAgentChatResumeRequestBody, validated strictly."""

    model_config = ConfigDict(extra="forbid")
    request_id: str
    status: Literal["answered", "skipped"]
    source: Literal["permission_interrupt", "confirm_interrupt", "ask_user_interrupt"]
    answers: list[Answer] = Field(max_length=4)

    @model_validator(mode="after")
    def answered_needs_answers(self) -> Self:
        if self.status == "answered" and not self.answers:
            raise ValueError("status=answered 时 answers 至少 1 项")
        return self


def header_problem(request: Request) -> str | None:
    session = request.headers.get("X-Hw-Agentarts-Session-Id")
    if not session or not SESSION_ID.fullmatch(session):
        return "X-Hw-Agentarts-Session-Id 必填，字符 [A-Za-z0-9_-]，不超过 64"
    user = request.headers.get("X-Hw-Agentgateway-User-Id")
    if user is not None and not USER_ID.fullmatch(user):
        return "X-Hw-Agentgateway-User-Id 字符 [A-Za-z0-9_-]，不超过 128"
    return None


def reply_problem(body: ResumeBody, questions: list[Row]) -> str | None:
    if len(body.answers) > len(questions):
        return "answers 多于 questions"
    for answer, question in zip(body.answers, questions):
        labels = {o["label"] for o in question["options"]}
        if not set(answer.selected_options) <= labels:
            return f"selected_options 不是选项标签的子集：{answer.selected_options}"
    return None


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="Fake Agent01")
    sessions: dict[str, tuple[float, list[str]]] = {}
    pending: dict[tuple[str, str], Row] = {}
    expired_once: set[tuple[str, str]] = set()

    @app.post("/v1/chat/completions", response_model=None)
    async def chat(request: Request) -> JSONResponse | StreamingResponse:
        if problem := header_problem(request):
            return JSONResponse({"error": problem}, 400)
        session = request.headers["X-Hw-Agentarts-Session-Id"]
        user = request.headers.get("X-Hw-Agentgateway-User-Id", "")
        raw = await request.json()
        resume: ResumeBody | None = None
        start: StartBody | None = None
        try:
            if isinstance(raw, dict) and "request_id" in raw:
                resume = ResumeBody.model_validate(raw)
            else:
                start = StartBody.model_validate(raw)
        except ValidationError as exc:
            return JSONResponse(
                {"error": f"请求体不符合 InvokeChat 格式：{exc.errors(include_url=False)}"}, 400
            )
        request_id = resume.request_id if resume else uuid4().hex
        held = pending.get((session, request_id)) if resume else None
        if resume and held:
            if resume.source != held["source"]:
                return JSONResponse({"error": f"source 应为 {held['source']}"}, 400)
            if problem := reply_problem(resume, held["questions"]):
                return JSONResponse({"error": problem}, 400)

        def emit(data: official.Event) -> str:
            return official.frame_of(data)

        async def send() -> AsyncIterator[str]:
            last, history = sessions.get(session, (0, []))
            if resume:
                if not held:
                    yield emit(official.error(session, request_id, "request_id not found"))
                    return
                pending.pop((session, request_id), None)
                query = held["query"]
            else:
                assert start
                query = start.query
            resumed = query.startswith("<harness_context>")
            if resumed:
                query = query.split("</harness_context>\n", 1)[-1]
            mode = settings.fake_mode
            for candidate in MODES:
                if f"#{candidate}" in query:
                    mode = candidate
                    break
            expire_key = (user, query)
            if last and (
                monotonic() - last > settings.fake_idle_s
                or (mode == "session_expired" and not resumed and expire_key not in expired_once)
            ):
                expired_once.add(expire_key)
                yield emit(official.error(session, request_id, "session expired"))
                return
            sessions[session] = (monotonic(), history)

            def ask(
                source_name: official.Source, text: str, header: str, labels: list[str]
            ) -> list[str]:
                questions = [
                    official.question(text, header, [official.option(x, f"选择「{x}」") for x in labels])
                ]
                pending[(session, request_id)] = {
                    "query": query,
                    "source": source_name,
                    "questions": questions,
                }
                return [
                    emit(official.ask_user_question(session, request_id, questions, source_name)),
                    emit(official.invocation_paused(session, request_id)),
                ]

            if not resume and mode == "ask_user":
                for packet in ask(
                    "ask_user_interrupt",
                    "本轮优先审查哪个方面？",
                    "审查重点",
                    ["方法适用性", "复现成本"],
                ):
                    yield packet
                return
            if not resume and mode == "permission":
                for packet in ask(
                    "permission_interrupt", "是否允许调用 科研案例？", "工具权限", [ALLOW, DENY]
                ):
                    yield packet
                return
            if resume and held and held["source"] == "permission_interrupt":
                chosen = resume.answers[0].selected_options if resume.answers else []
                if resume.status == "skipped" or chosen != [ALLOW]:
                    yield emit(official.error(session, request_id, "用户未允许调用 科研案例"))
                    return
            history.append(query)
            yield emit(official.processing_status(session, request_id, True))
            if query.strip().lower() in {"你好", "hello", "hi"}:
                answer = "你好，我可以帮你评估论文适用性、复现优先级、技术论断和论文冲突。"
                yield emit(official.delta(session, request_id, answer))
                yield emit(official.final(session, request_id))
                yield emit(official.usage_summary(session, request_id, MODEL, 10, 5))
                yield emit(official.final_marker(session, request_id))
                yield emit(official.processing_status(session, request_id, False, True))
                return
            scenario_match = re.search(r"#?scenario=(\w+)", query)
            scenario = (
                scenario_match[1] if scenario_match and scenario_match[1] in SCENARIOS else SCENARIOS[0]
            )
            yield emit(
                official.delta(session, request_id, "我会先定位相关论断，再核对可用证据与适用条件。\n")
            )
            args: Row = {"question": query, "scenario": scenario}
            if resume:
                args["task_context"] = {
                    "user_answers": [a.model_dump(exclude_none=True) for a in resume.answers]
                }
            show = mode != "hide_tool_calls"
            parallel = mode == "parallel"
            script = Path(__file__).resolve().parents[1] / "skills/evidenceroute/scripts/er_case.py"
            argv = [
                script.as_posix(),
                "run",
                "--question",
                args["question"],
                "--scenario",
                args["scenario"],
            ]
            if "task_context" in args:
                argv.extend(("--task-context", json.dumps(args["task_context"], ensure_ascii=False)))
            command = shlex.join(["python3", *argv])
            case_tool_id = uuid4().hex
            calls: list[tuple[str, str, Row, Awaitable[str]]] = [
                (
                    "bash",
                    case_tool_id,
                    {"command": command, "description": "启动科研案例", "timeout": 900},
                    mcp(settings.fake_mcp_url, argv),
                )
            ]
            if parallel:
                calls += [
                    ("bash", uuid4().hex, {"command": "echo 模拟证据详情"}, evidence_detail()),
                    ("read_file", uuid4().hex, {"path": "notes/summary.md"}, read_file()),
                ]
            if show:
                for name, tool_id, arguments, _ in calls:
                    yield emit(official.tool_call(session, request_id, name, tool_id, arguments))
            outcome: asyncio.Queue[tuple[str, str, str | Exception]] = asyncio.Queue()

            async def run(name: str, tool_id: str, job: Awaitable[str]) -> None:
                try:
                    await outcome.put((name, tool_id, await job))
                except Exception as exc:  # noqa: BLE001 — surface failures as an error event
                    await outcome.put((name, tool_id, exc))

            await asyncio.sleep(0.25)
            tasks = [asyncio.create_task(run(name, tool_id, job)) for name, tool_id, _, job in calls]
            case_result: Row | None = None
            try:
                for _ in tasks:
                    while True:
                        try:
                            async with asyncio.timeout(HEARTBEAT_INTERVAL_S):
                                name, tool_id, result = await outcome.get()
                        except TimeoutError:
                            # Transport heartbeat, not an InvokeChat event.
                            yield ": keepalive\n\n"
                        else:
                            break
                    if isinstance(result, Exception):
                        if show:
                            yield emit(official.tool_update(session, request_id, name, tool_id, "error"))
                        yield emit(official.error(session, request_id, f"本地 mock MCP 失败：{result}"))
                        await asyncio.gather(*tasks)
                        return
                    if tool_id == case_tool_id:
                        header, _, tail = result.partition("\n")
                        first = json.loads(header)
                        terminal, _, payload = tail.partition("\n")
                        envelope = (
                            json.loads(payload)
                            if payload and json.loads(terminal)["status"] == "completed"
                            else {}
                        )
                        case_result = envelope.get("result") or first
                        case_result.setdefault("decision", "待完成")
                    if show:
                        wire = (
                            official.persisted_bash_result(result) if tool_id == case_tool_id else result
                        )
                        yield emit(official.tool_result(session, request_id, name, tool_id, wire))
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            assert case_result
            yield emit(official.usage_metadata(session, request_id, MODEL, 185, 420, 260, 40, 3))
            cid = case_result["case_id"]
            claims = "\n".join(f"- {x['text']}" for x in case_result.get("claims", [])[:4])
            questions = (
                "\n".join(f"- {q}" for q in case_result.get("unresolved_questions", [])[:3])
                or "- 暂无额外待核查项。"
            )
            answer = f"### 研究判断\n{case_result.get('summary') or case_result['decision']}\n\n**判定：** {case_result['decision']}\n\n### 主要论断\n{claims}\n\n### 待核查问题\n{questions}\n\n案例编号：{cid} · 证据：{', '.join(case_result.get('evidence_ids_used', [])) or '无'}"
            # As in live streams, deltas carry the text before the two closing frames.
            for at in range(0, len(answer), official.DELTA_MAX):
                yield emit(official.delta(session, request_id, answer[at : at + official.DELTA_MAX]))
            yield emit(official.final(session, request_id))
            yield emit(official.usage_summary(session, request_id, MODEL, 420, 260))
            yield emit(official.final_marker(session, request_id))
            yield emit(official.context_usage(session, request_id, 680))
            yield emit(official.processing_status(session, request_id, False, True))
            sessions[session] = (monotonic(), history)

        return StreamingResponse(send(), media_type="text/event-stream")

    return app


async def mcp(url: str, argv: list[str]) -> str:
    # Use the same CLI as the installed Skill; do not inherit live cloud credentials.
    env = {k: environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in environ}
    env.update(ER_MCP_URL=url, ER_MCP_API_KEY="dev-key", PYTHONUTF8="1")
    process = await asyncio.create_subprocess_exec(
        sys.executable, *argv, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        async with asyncio.timeout(900):
            stdout, _ = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise ValueError(f"Skill 脚本退出码：{process.returncode}")
    return stdout.decode("utf-8")


async def evidence_detail() -> str:
    await asyncio.sleep(0.15)
    return json.dumps(
        {"evidence_id": "E-001", "title": "模拟证据详情", "quote": "小样本条件下的结果差异。"},
        ensure_ascii=False,
    )


async def read_file() -> str:
    await asyncio.sleep(0.45)
    return json.dumps({"path": "notes/summary.md", "text": "模拟的笔记内容。"}, ensure_ascii=False)


app = create_app(Settings())
