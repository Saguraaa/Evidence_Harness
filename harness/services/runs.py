import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from ulid import ULID

from contracts import ErrorCode, EventType, ResumeRequest, Span, iso, now
from harness.events.redact import redact
from harness.ports import Agent01Client, DomainError, Repo, Row, Statement
from harness.settings import Settings

from .case_fetch import CaseFetch, detect_cases
from .common import MalformedEvent, event, ident, need, one
from .span_builder import millis

LOG = logging.getLogger("harness")

AGENT_EVENTS = frozenset(
    {
        EventType.DELTA,
        EventType.FINAL,
        EventType.ERROR,
        EventType.TOOL_CALL,
        EventType.TOOL_UPDATE,
        EventType.TOOL_RESULT,
        EventType.PROCESSING,
        EventType.USAGE,
        EventType.USAGE_SUMMARY,
        EventType.CONTEXT_USAGE,
        EventType.REASONING,
        EventType.ASK,
        EventType.PAUSED,
        EventType.INTERRUPT_RESULT,
        EventType.KEEPALIVE,
    }
)
ASK_SOURCES = ("permission_interrupt", "confirm_interrupt", "ask_user_interrupt")
FINAL_MODES = ("patch_segment", "replace_turn", "append")


def classify(name: str) -> EventType:
    # Agent01 may only produce official events; local event names (session.rotated, case.*) stay unknown.
    try:
        kind = EventType(name)
    except ValueError:
        return EventType.UNKNOWN
    return kind if kind in AGENT_EVENTS else EventType.UNKNOWN


def tool_ref(row: Row) -> str | None:
    value = row.get("tool_call_id")
    return value if isinstance(value, str) and value else None


def check_questions(row: Row) -> None:
    questions = need(row, list, "questions")
    if not 1 <= len(questions) <= 4:
        raise MalformedEvent("questions 应为 1–4 项")
    for question in questions:
        need(question, str, "question")
        need(question, bool, "multi_select")
        options = need(question, list, "options")
        if len(options) > 4:
            raise MalformedEvent("options 最多 4 项")
        for option in options:
            need(option, str, "label")


@dataclass
class Waiter:
    request_id: str
    source: str
    span: Span
    future: asyncio.Future[ResumeRequest]


@dataclass
class Turn:
    """What one run has seen on the wire. Spans and detected cases survive a session replay; the rest restarts."""

    tools: dict[str, Span] = field(default_factory=dict)
    placeholders: dict[str, Span] = field(default_factory=dict)
    associations: dict[str, tuple[Span, Span | None]] = field(default_factory=dict)
    known: dict[str, str] = field(default_factory=dict)
    packets: list[tuple[str, Row]] = field(default_factory=list)
    deltas: str = ""
    final: Row | None = None
    error: str | None = None
    agent_error: bool = False
    ask: Row | None = None

    def restart(self) -> None:
        self.packets.clear()
        self.deltas, self.final, self.error, self.agent_error, self.ask = "", None, None, False, None

    def answer(self) -> str:
        # Streamed text is the answer. chat.final.content is capped at 2048, so it only wins when nothing
        # was streamed, or when it replaces the whole turn with a longer text.
        if self.final is None:
            return self.deltas
        content, mode = self.final["content"], self.final["final_mode"]
        if not self.deltas or (mode == "replace_turn" and len(content) > len(self.deltas)):
            return content
        return self.deltas


class Runs:
    def __init__(self, repo: Repo, agent: Agent01Client, cases: CaseFetch, settings: Settings) -> None:
        self.repo, self.agent, self.cases, self.settings = repo, agent, cases, settings
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.waiters: dict[str, Waiter] = {}
        self.creating = asyncio.Lock()
        self.stop_reasons: dict[str, str] = {}

    async def row(self, run_id: str) -> Row:
        return await one(
            self.repo,
            "SELECT r.*,c.task_id FROM runs r JOIN conversations c ON c.id=r.conversation_id WHERE run_id=?",
            run_id,
        )

    async def start(self, cv: str, query: str) -> Row:
        if not query.strip():
            raise DomainError(ErrorCode.BAD_REQUEST, "请输入研究问题")
        async with self.creating:
            conversation = await one(self.repo, "SELECT task_id FROM conversations WHERE id=?", cv)
            if await self.repo.query(
                "SELECT run_id FROM runs WHERE conversation_id=? AND status IN ('running','waiting')",
                (cv,),
            ):
                raise DomainError(ErrorCode.CONFLICT, "该对话已有一轮正在进行")
            run = {
                "run_id": ident("run"),
                "conversation_id": cv,
                "task_id": conversation["task_id"],
                "user_id": self.settings.user_id,
                "started_at": iso(),
                "status": "running",
            }
            root = Span(
                id=ident("sp"),
                kind="run",
                label="Agent01 · 本轮运行",
                started_at=millis(run["started_at"]),
            )
            ev = event(run, EventType.STARTED, {"span": root.model_dump(), "user_id": run["user_id"]})
            await self.repo.emit(
                ev,
                (
                    "INSERT INTO runs(run_id,conversation_id,user_id,status,started_at) VALUES (?,?,?,?,?)",
                    (run["run_id"], cv, run["user_id"], "running", run["started_at"]),
                ),
                self.message(run, "user", query),
            )
            self.track(run["run_id"], asyncio.create_task(self.execute(run, root, query)))
            return run

    def track(self, run_id: str, task: asyncio.Task[None]) -> None:
        self.tasks[run_id] = task

        def done(finished: asyncio.Task[None]) -> None:
            self.tasks.pop(run_id, None)
            if not finished.cancelled() and (exc := finished.exception()):
                LOG.error("后台任务 %s：%s", run_id, exc)

        task.add_done_callback(done)

    @staticmethod
    def message(run: Row, role: str, content: str) -> Statement:
        return (
            "INSERT INTO messages VALUES (?,?,?,?,?,?)",
            (ident("msg"), run["conversation_id"], run["run_id"], role, content, iso()),
        )

    async def session(self, run: Row, root: Span, forced: bool = False) -> tuple[str, bool]:
        cv, run_id = run["conversation_id"], run["run_id"]
        rows = await self.repo.query(
            "SELECT * FROM agent_sessions WHERE conversation_id=? ORDER BY rowid DESC LIMIT 1", (cv,)
        )
        old = rows[0] if rows else None
        reason = "error" if forced else None
        if old and not forced:
            if (
                now() - datetime.fromisoformat(old["started_at"])
            ).total_seconds() > self.settings.agent01_max_lifetime_s - 600:
                reason = "max_lifetime"
            elif (
                now() - datetime.fromisoformat(old["last_active_at"])
            ).total_seconds() > self.settings.agent01_idle_timeout_s - 60:
                reason = "idle"
            else:
                await self.repo.write(
                    ("UPDATE runs SET agent_session_id=? WHERE run_id=?", (old["id"], run_id))
                )
                return old["agentarts_session_id"], False
        new_id, remote, stamp = ident("as"), f"ER-{ULID()}", iso()
        stmts: list[Statement] = [
            ("INSERT INTO agent_sessions VALUES (?,?,?,?,?,NULL)", (new_id, cv, remote, stamp, stamp)),
            ("UPDATE runs SET agent_session_id=? WHERE run_id=?", (new_id, run_id)),
        ]
        if old:
            stmts.insert(0, ("UPDATE agent_sessions SET ended_reason=? WHERE id=?", (reason, old["id"])))
            timestamp = millis(stamp)
            span = Span(
                id=ident("sp"),
                kind="session",
                label="会话接续 · " + str(reason),
                parent_span_id=root.id,
                started_at=timestamp,
                ended_at=timestamp,
                status="ok",
            )
            await self.repo.emit(
                event(
                    run,
                    EventType.ROTATED,
                    {
                        "span": span.model_dump(),
                        "reason": reason,
                        "previous": old["agentarts_session_id"],
                        "agentarts_session_id": remote,
                    },
                ),
                *stmts,
            )
        else:
            await self.repo.write(*stmts)
        return remote, bool(old)

    async def envelope(self, run: Row, query: str) -> str:
        rows = await self.repo.query(
            "SELECT r.run_id,u.content AS question,a.content AS answer FROM runs r JOIN messages u ON u.run_id=r.run_id AND u.role='user' JOIN messages a ON a.run_id=r.run_id AND a.role='assistant' WHERE r.conversation_id=? AND r.run_id<>? ORDER BY r.rowid DESC LIMIT ?",
            (run["conversation_id"], run["run_id"], self.settings.history_turns),
        )
        turns = [{"user": x["question"], "assistant": x["answer"][:1500]} for x in reversed(rows)]
        cases = await self.repo.query(
            "SELECT rc.case_id FROM run_cases rc JOIN runs r ON r.run_id=rc.run_id WHERE r.conversation_id=? AND r.run_id<>? ORDER BY rc.rowid DESC LIMIT ?",
            (run["conversation_id"], run["run_id"], self.settings.history_turns),
        )
        data = {
            "history": {
                "note": "此为接续会话，历史仅供上下文",
                "turns": turns,
                "case_ids": [x["case_id"] for x in cases],
            }
        }
        return f"<harness_context>{json.dumps(data, ensure_ascii=False)}</harness_context>\n{query}"

    def expired(self, message: str) -> bool:
        s = message.lower()
        return "session" in s and any(
            x.lower() != "session" and x.lower() in s for x in self.settings.session_expired_patterns
        )

    async def resume(self, run_id: str, reply: ResumeRequest) -> Row:
        await self.row(run_id)
        pending = self.waiters.get(run_id)
        if not pending or pending.request_id != reply.request_id or pending.future.done():
            raise DomainError(ErrorCode.CONFLICT, "该问题已失效或不是当前请求")
        if pending.source != reply.source:
            raise DomainError(ErrorCode.BAD_REQUEST, f"source 应为 {pending.source}")
        pending.future.set_result(reply)
        return await self.row(run_id)

    async def stop(self, run_id: str) -> Row:
        row = await self.row(run_id)
        if row["status"] in ("running", "waiting") and run_id in self.tasks:
            self.stop_reasons[run_id] = "user"
            self.tasks[run_id].cancel()
            await asyncio.gather(self.tasks[run_id], return_exceptions=True)
        return await self.row(run_id)

    async def finish(
        self,
        run: Row,
        root: Span,
        status: Literal["ok", "error", "interrupted"],
        answer: str = "",
        reason: str | None = None,
    ) -> None:
        stamp = iso()
        root.ended_at, root.status = millis(stamp), status
        state = {"ok": "completed", "error": "error", "interrupted": "interrupted"}[status]
        stmts: list[Statement] = [
            (
                "UPDATE runs SET status=?,ended_at=?,interrupted_reason=? WHERE run_id=? AND status IN ('running','waiting')",
                (state, stamp, reason, run["run_id"]),
            )
        ]
        history = [
            ev
            for ev in await self.repo.events(conversation=run["conversation_id"])
            if ev.run_id == run["run_id"]
        ]
        pending_spans = {
            ev.data["span"]["id"]: Span.model_validate(ev.data["span"])
            for ev in history
            if "span" in ev.data
        }
        closed = []
        for span in pending_spans.values():
            if span.kind == "run" or span.ended_at is not None:
                continue
            span.ended_at = root.ended_at
            span.status = "interrupted" if status == "ok" else status
            closed.append(span.model_dump())
        if answer and status == "ok":
            stmts.append(self.message(run, "assistant", answer))
        await self.repo.emit(
            event(
                run,
                EventType.INTERRUPTED if status == "interrupted" else EventType.FINISHED,
                {"span": root.model_dump(), "closed_spans": closed, "reason": reason, "status": state},
            ),
            *stmts,
        )

    async def ingest(
        self, run: Row, root: Span, session: str, turn: Turn, name: str, row: Row
    ) -> EventType:
        """Record one official Agent01 event: its span (if any), case detection and the turn state."""
        run_id = run["run_id"]
        kind = classify(name)
        turn.packets.append((name, row))
        ts = int(now().timestamp() * 1000)
        items: list[Statement] = [
            (
                "UPDATE agent_sessions SET last_active_at=? WHERE agentarts_session_id=?",
                (iso(), session),
            )
        ]
        if "request_id" in row:
            items.append(
                ("UPDATE runs SET request_id=? WHERE run_id=?", (str(row["request_id"]), run_id))
            )
        data: Row = {"payload": row, "agentarts_session_id": session, "user_id": run["user_id"]}
        if kind == EventType.UNKNOWN:
            data["event_name"] = name
        span: Span | None = None
        problem: str | None = None
        tool_id: str | None = None
        try:
            if kind == EventType.DELTA:
                turn.deltas += need(row, str, "content")
            elif kind == EventType.FINAL:
                if "content" not in row and "final_mode" not in row:
                    # The trailing completion frame is recorded, but carries no answer update.
                    need(row, bool, "is_complete")
                    if turn.final is None:
                        raise MalformedEvent("结束标记之前未收到正文 final")
                else:
                    content = need(row, str, "content")
                    mode = need(row, str, "final_mode")
                    if mode not in FINAL_MODES:
                        raise MalformedEvent(f"final_mode 不是官方取值：{mode}")
                    turn.final = {"content": content, "final_mode": mode}
            elif kind == EventType.ERROR:
                turn.error, turn.agent_error = need(row, str, "error"), True
            elif kind == EventType.TOOL_CALL:
                call = need(row, dict, "tool_call")
                label = need(call, str, "name")
                arguments = need(call, dict, "arguments")
                tool_id = tool_ref(call)
                if tool_id is None:
                    problem = "缺少 tool_call_id，无法配对"
                elif tool_id in turn.tools:
                    problem = f"tool_call_id 重复：{tool_id}"
                else:
                    span = Span(
                        id=ident("sp"),
                        parent_span_id=root.id,
                        kind="tool",
                        label=label,
                        started_at=ts,
                        data={"input": arguments, "agent_id": "Agent01 · " + label},
                    )
                    turn.tools[tool_id] = span
                    if "run_eviroute_case" in label:
                        turn.placeholders[tool_id] = Span(
                            id=ident("sp"),
                            parent_span_id=span.id,
                            kind="case",
                            label="案例执行中",
                            started_at=ts,
                        )
            elif kind == EventType.TOOL_UPDATE:
                progress = need(row, str, "status")
                tool_id = tool_ref(row)
                if tool_id is None:
                    problem = "缺少 tool_call_id，无法配对"
                elif tool_id not in turn.tools:
                    problem = f"tool_call_id {tool_id} 没有对应的 tool_call"
                elif progress == "error":
                    span = turn.tools[tool_id]
                    span.ended_at, span.status = ts, "error"
                    span.data["error"] = row
            elif kind == EventType.TOOL_RESULT:
                result = need(row, str, "result")
                need(row, str, "tool_name")
                tool_id = tool_ref(row)
                if tool_id is None:
                    problem = "缺少 tool_call_id，无法配对"
                elif tool_id not in turn.tools:
                    problem = f"tool_call_id {tool_id} 没有对应的 tool_call"
                else:
                    span = turn.tools[tool_id]
                    span.ended_at = ts
                    span.status = "error" if span.status == "error" else "ok"
                    span.data["output"] = result
                    if "run_eviroute_case" in row["tool_name"]:
                        mapped = detect_cases([(name, row)])
                        for cid in mapped:
                            p = turn.placeholders.get(tool_id)
                            if p and any(pair[1] is p for pair in turn.associations.values()):
                                p = None
                            turn.associations[cid] = (span, p)
                        if not mapped and (p := turn.placeholders.get(tool_id)):
                            p.ended_at, p.status = ts, span.status
            elif kind == EventType.USAGE:
                meta = need(row, dict, "metadata")
                model = need(meta, str, "usage_metadata", "model_name")
                latency = need(meta, (int, float), "total_latency_ms")
                span = Span(
                    id=ident("sp"),
                    parent_span_id=root.id,
                    kind="model",
                    label=model,
                    started_at=ts - max(0, round(latency)),
                    ended_at=ts,
                    status="ok",
                    data={"agent_id": "Agent01 · 模型", "usage": meta},
                )
            elif kind == EventType.ASK:
                request = need(row, str, "request_id")
                source = need(row, str, "source")
                if source not in ASK_SOURCES:
                    raise MalformedEvent(f"source 不是官方取值：{source}")
                check_questions(row)
                span = Span(
                    id=ident("sp"),
                    parent_span_id=root.id,
                    kind="wait",
                    label="等待用户",
                    started_at=ts,
                    data={"questions": row["questions"], "source": source},
                )
                turn.ask = row
                self.waiters[run_id] = Waiter(
                    request, source, span, asyncio.get_running_loop().create_future()
                )
                items.append(("UPDATE runs SET status='waiting' WHERE run_id=?", (run_id,)))
        except MalformedEvent as exc:
            turn.error, turn.agent_error = f"{name} {exc}", False
            data["error"] = turn.error
            await self.repo.emit(event(run, kind, data, "agent01", "error"), *items)
            return kind
        if span:
            data["span"] = span.model_dump()
        status = "error" if kind == EventType.ERROR else None
        if problem:
            data["error"], status = f"{name} {problem}", "error"
        await self.repo.emit(event(run, kind, data, "agent01", status), *items)
        if kind == EventType.TOOL_CALL and span and tool_id in turn.placeholders:
            await self.repo.emit(
                event(
                    run, EventType.RUNNING, {"span": turn.placeholders[tool_id].model_dump()}, "mas_mcp"
                )
            )
        if (
            kind == EventType.TOOL_RESULT
            and tool_id
            and (p := turn.placeholders.get(tool_id))
            and p.ended_at is not None
        ):
            await self.repo.emit(event(run, EventType.RUNNING, {"span": p.model_dump()}, "mas_mcp"))
        if kind in (EventType.DELTA, EventType.FINAL, EventType.TOOL_RESULT):
            for cid, method in detect_cases(turn.packets).items():
                if cid in turn.known and (turn.known[cid] == method or method == "text"):
                    continue
                turn.known[cid] = method
                anchor, placeholder = turn.associations.get(cid, (None, None))
                stmt = (
                    "INSERT INTO run_cases VALUES (?,?,?,'pending',NULL) ON CONFLICT(run_id,case_id) DO UPDATE SET detected_by=excluded.detected_by",
                    (run_id, cid, method),
                )
                await self.repo.emit(
                    event(
                        run,
                        EventType.DETECTED,
                        {
                            "case_id": cid,
                            "detected_by": method,
                            "anchor": anchor.model_dump() if anchor else None,
                            "placeholder": placeholder.model_dump() if placeholder else None,
                        },
                    ),
                    stmt,
                )
        return kind

    async def execute(self, run: Row, root: Span, query: str) -> None:
        run_id = run["run_id"]
        turn = Turn()
        try:
            for attempt in range(2):
                session, rotated = await self.session(run, root, bool(attempt))
                body: Row = {"query": await self.envelope(run, query) if rotated else query}
                turn.restart()
                while True:
                    turn.ask = None
                    async for name, raw in self.agent.stream(session, run["user_id"], body):
                        kind = await self.ingest(run, root, session, turn, name, raw)
                        if turn.error or (kind == EventType.PAUSED and turn.ask):
                            break
                    if turn.error or turn.final is not None or not turn.ask:
                        break
                    waiter = self.waiters[run_id]
                    reply = await waiter.future
                    self.waiters.pop(run_id, None)
                    waiter.span.ended_at, waiter.span.status = int(now().timestamp() * 1000), "ok"
                    await self.repo.emit(
                        event(
                            run,
                            EventType.ANSWERED,
                            {
                                "span": waiter.span.model_dump(),
                                "status": reply.status,
                                "source": reply.source,
                                "answers": [a.model_dump(exclude_none=True) for a in reply.answers],
                            },
                        ),
                        ("UPDATE runs SET status='running' WHERE run_id=?", (run_id,)),
                    )
                    body = reply.model_dump(exclude={"contract_version"}, exclude_none=True)
                if not (turn.error and turn.agent_error and self.expired(turn.error) and attempt == 0):
                    if not turn.error and turn.final is None:
                        turn.error = "连接结束前未收到 chat.final"
                    break
            if turn.error:
                await self.finish(run, root, "error", reason=redact(turn.error))
            else:
                await self.finish(run, root, "ok", turn.answer())
            await self.cases.fetch(run)
        except asyncio.CancelledError:
            if (await self.row(run_id))["status"] in ("running", "waiting"):
                await self.finish(
                    run, root, "interrupted", reason=self.stop_reasons.get(run_id, "shutdown")
                )
            raise
        except Exception as exc:  # noqa: BLE001 — surface failures at the async boundary
            LOG.error("运行 %s：%s", run_id, exc)
            if (await self.row(run_id))["status"] in ("running", "waiting"):
                await self.repo.emit(event(run, EventType.ERROR, {"message": str(exc)}, status="error"))
                await self.finish(run, root, "error", reason=redact(str(exc)))
                await self.cases.fetch(run)
        finally:
            self.waiters.pop(run_id, None)
            self.stop_reasons.pop(run_id, None)

    async def shutdown(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
