import asyncio
import json
import logging
from datetime import datetime
from typing import Literal

from ulid import ULID

from contracts import ErrorCode, EventType, ResumeRequest, Span, iso, now
from harness.events.redact import redact
from harness.ports import Agent01Client, DomainError, Repo, Row, Statement
from harness.settings import Settings

from .case_fetch import CaseFetch, detect_cases, payload, text
from .common import event, ident, one
from .span_builder import millis

LOG = logging.getLogger("harness")


class Runs:
    def __init__(self, repo: Repo, agent: Agent01Client, cases: CaseFetch, settings: Settings) -> None:
        self.repo, self.agent, self.cases, self.settings = repo, agent, cases, settings
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.waiters: dict[str, tuple[str, asyncio.Future[ResumeRequest]]] = {}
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
        if not pending or pending[0] != reply.request_id or pending[1].done():
            raise DomainError(ErrorCode.CONFLICT, "该问题已失效或不是当前请求")
        pending[1].set_result(reply)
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

    async def execute(self, run: Row, root: Span, query: str) -> None:
        run_id = run["run_id"]
        answer = ""
        packets: list[tuple[str, Row]] = []
        tools: dict[str, Span] = {}
        placeholders: dict[str, Span] = {}
        associations: dict[str, tuple[Span, Span | None]] = {}
        known: dict[str, str] = {}
        error: str | None = None
        try:
            for attempt in range(2):
                session, rotated = await self.session(run, root, bool(attempt))
                body: Row = {"query": await self.envelope(run, query) if rotated else query}
                answer = ""
                packets.clear()
                final_seen = False
                error = None
                while True:
                    ask: Row | None = None
                    async for name, raw in self.agent.stream(session, run["user_id"], body):
                        row = payload(raw)
                        try:
                            kind = EventType(name)
                            if not (name.startswith("chat.") or kind == EventType.CONTEXT_USAGE):
                                kind = EventType.UNKNOWN
                        except ValueError:
                            kind = EventType.UNKNOWN
                        packets.append((name, raw))
                        ts = int(now().timestamp() * 1000)
                        request = row.get("request_id")
                        items: list[Statement] = [
                            (
                                "UPDATE agent_sessions SET last_active_at=? WHERE agentarts_session_id=?",
                                (iso(), session),
                            )
                        ]
                        if request:
                            items.append(
                                ("UPDATE runs SET request_id=? WHERE run_id=?", (str(request), run_id))
                            )
                        data: Row = {
                            "payload": raw,
                            "agentarts_session_id": session,
                            "user_id": run["user_id"],
                        }
                        if kind == EventType.UNKNOWN:
                            data["event_name"] = name
                        tool_id = str(
                            row.get("tool_call_id") or row.get("id") or row.get("tool_name") or ""
                        )
                        span: Span | None = None
                        if kind == EventType.TOOL_CALL:
                            label = str(row.get("tool_name") or row.get("name") or "工具调用")
                            span = Span(
                                id=ident("sp"),
                                parent_span_id=root.id,
                                kind="tool",
                                label=label,
                                started_at=ts,
                                data={
                                    "input": row.get("arguments", row.get("input")),
                                    "agent_id": "Agent01 · " + label,
                                },
                            )
                            tools[tool_id] = span
                            if "run_eviroute_case" in label:
                                placeholders[tool_id] = Span(
                                    id=ident("sp"),
                                    parent_span_id=span.id,
                                    kind="case",
                                    label="案例执行中",
                                    started_at=ts,
                                )
                        elif kind in (EventType.TOOL_RESULT, EventType.TOOL_UPDATE) and tool_id in tools:
                            candidate = tools[tool_id]
                            if kind == EventType.TOOL_RESULT or row.get("status") == "error":
                                span = candidate
                                span.ended_at = ts
                                span.status = (
                                    "error"
                                    if candidate.status == "error" or row.get("status") == "error"
                                    else "ok"
                                )
                                span.data["output" if kind == EventType.TOOL_RESULT else "error"] = (
                                    row.get("result", row.get("output", row))
                                )
                                if kind == EventType.TOOL_RESULT and "run_eviroute_case" in span.label:
                                    mapped = detect_cases([(name, {**row, "tool_name": span.label})])
                                    for cid in mapped:
                                        p = placeholders.get(tool_id)
                                        if p and any(pair[1] is p for pair in associations.values()):
                                            p = None
                                        associations[cid] = (span, p)
                                    if not mapped and (p := placeholders.get(tool_id)):
                                        p.ended_at, p.status = ts, span.status
                        elif kind == EventType.USAGE:
                            usage = row.get("usage_metadata", row.get("usage", row))
                            latency = usage.get("total_latency_ms") if isinstance(usage, dict) else None
                            span = Span(
                                id=ident("sp"),
                                parent_span_id=root.id,
                                kind="model",
                                label=str(row.get("model") or "模型调用"),
                                started_at=ts - max(0, round(latency or 0)),
                                ended_at=ts,
                                status="ok",
                                data={"agent_id": "Agent01 · 模型", "usage": usage},
                            )
                        elif kind == EventType.ASK:
                            ask = row
                            if request:
                                self.waiters[run_id] = (
                                    str(request),
                                    asyncio.get_running_loop().create_future(),
                                )
                            span = Span(
                                id=ident("sp"),
                                parent_span_id=root.id,
                                kind="wait",
                                label="等待用户",
                                started_at=ts,
                                data={"questions": row.get("questions")},
                            )
                            items.append(("UPDATE runs SET status='waiting' WHERE run_id=?", (run_id,)))
                        if span:
                            data["span"] = span.model_dump()
                        await self.repo.emit(
                            event(
                                run, kind, data, "agent01", "error" if kind == EventType.ERROR else None
                            ),
                            *items,
                        )
                        if kind == EventType.TOOL_CALL and tool_id in placeholders:
                            await self.repo.emit(
                                event(
                                    run,
                                    EventType.RUNNING,
                                    {"span": placeholders[tool_id].model_dump()},
                                    "mas_mcp",
                                )
                            )
                        if (
                            kind == EventType.TOOL_RESULT
                            and (p := placeholders.get(tool_id))
                            and p.ended_at is not None
                        ):
                            await self.repo.emit(
                                event(run, EventType.RUNNING, {"span": p.model_dump()}, "mas_mcp")
                            )
                        if kind in (EventType.DELTA, EventType.FINAL, EventType.TOOL_RESULT):
                            if kind == EventType.DELTA:
                                answer += text(row)
                            elif kind == EventType.FINAL:
                                answer = text(row) or answer
                                final_seen = True
                            if kind == EventType.TOOL_RESULT and tool_id in tools:
                                packets[-1] = (
                                    name,
                                    {**row, "tool_name": row.get("tool_name") or tools[tool_id].label},
                                )
                            for cid, method in detect_cases(packets).items():
                                if cid in known and (known[cid] == method or method == "text"):
                                    continue
                                known[cid] = method
                                anchor, placeholder = associations.get(cid, (None, None))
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
                                            "placeholder": placeholder.model_dump()
                                            if placeholder
                                            else None,
                                        },
                                    ),
                                    stmt,
                                )
                        if kind == EventType.ERROR:
                            error = text(row) or json.dumps(row, ensure_ascii=False)
                            break
                        if kind == EventType.PAUSED and ask:
                            break
                    if error or final_seen or not ask:
                        break
                    if run_id not in self.waiters:
                        error = "交互事件缺少 request_id"
                        break
                    reply = await self.waiters[run_id][1]
                    self.waiters.pop(run_id, None)
                    evs = await self.repo.events(conversation=run["conversation_id"])
                    waiting = next(
                        e for e in reversed(evs) if e.run_id == run_id and e.type == EventType.ASK
                    )
                    wait = Span.model_validate(waiting.data["span"])
                    wait.ended_at, wait.status = int(now().timestamp() * 1000), "ok"
                    await self.repo.emit(
                        event(
                            run,
                            EventType.ANSWERED,
                            {"span": wait.model_dump(), "answers": reply.answers},
                        ),
                        ("UPDATE runs SET status='running' WHERE run_id=?", (run_id,)),
                    )
                    body = reply.model_dump(exclude={"contract_version"})
                if not (error and self.expired(error) and attempt == 0):
                    if not error and not final_seen:
                        error = "连接结束前未收到 chat.final"
                    break
            if error:
                await self.finish(run, root, "error", reason=redact(error))
            else:
                await self.finish(run, root, "ok", answer)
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
