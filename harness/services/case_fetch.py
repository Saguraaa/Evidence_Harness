import ast
import asyncio
import json
import re
from time import monotonic

from contracts import EventType, Span, iso, now
from harness.ports import CaseDataSource, Repo, Row, Statement

from .common import MalformedEvent, event, tool_arguments
from .graph import build, merge, persist
from .span_builder import case_spans

CASE = re.compile(r"\bER-[0-9A-F]{10}\b")
CASE_COMMAND = re.compile(r"(?:^|[\s/])er_case\.py['\"]?\s+run(?:\s|$)")
SESSION = re.compile(r"[!-~]{1,256}")
RUNTIME_SESSION = re.compile(r"[A-Za-z0-9_-]{1,64}")


def is_case_tool(name: str, arguments: Row) -> bool:
    command = arguments.get("command")
    return name == "bash" and isinstance(command, str) and CASE_COMMAND.search(command) is not None


# Only accept a quoted string literal in the observed successful bash envelope.
_CONTENT = re.compile(
    r"success=True data=\{'content': ('(?:[^'\\\r\n]|\\.)*'|\"(?:[^\"\\\r\n]|\\.)*\")\} error=None"
)
_PREVIEW = re.compile(
    r"<persisted-output>\nOutput too large \([0-9]+(?:\.[0-9]+)?KB\)\. Full output saved to: [^\n]+\n\n"
    r"Preview \(first 2KB\):\n([^\n]+)\n"
)


def case_header(result: str) -> tuple[str, str | None, str] | None:
    if len(result) > 32_768 or not (wire := _CONTENT.fullmatch(result)):
        return None
    try:
        content = ast.literal_eval(wire[1])
        if not content.endswith("\n...\n</persisted-output>") or not (
            preview := _PREVIEW.match(content)
        ):
            return None
        row = json.loads(preview[1])
    except (ValueError, SyntaxError, RecursionError):
        return None
    if (
        not isinstance(row, dict)
        or row.get("tool") != "run_eviroute_case"
        or row.get("status") != "running"
    ):
        return None
    case, runtime, session = row.get("case_id"), row.get("runtime_session_id"), row.get("mcp_session_id")
    if not isinstance(case, str) or not CASE.fullmatch(case):
        return None
    if not isinstance(runtime, str) or not RUNTIME_SESSION.fullmatch(runtime):
        return None
    if "mcp_session_id" not in row or (
        session is not None and (not isinstance(session, str) or not SESSION.fullmatch(session))
    ):
        return None
    return case, session, runtime


def detect_cases(packets: list[tuple[str, Row]]) -> dict[str, str]:
    tools: dict[str, bool] = {}
    found: dict[str, str] = {}
    deltas = ""
    for kind, row in packets:
        if kind == EventType.TOOL_CALL:
            call = row.get("tool_call")
            if isinstance(call, dict):
                ident = call.get("tool_call_id")
                try:
                    args = tool_arguments(call)
                except MalformedEvent:
                    continue
                if isinstance(ident, str):
                    tools.setdefault(ident, is_case_tool(call.get("name", ""), args))
        elif kind == EventType.TOOL_RESULT:
            result = row["result"]
            ident = row.get("tool_call_id")
            if (
                isinstance(ident, str)
                and tools.get(ident)
                and row.get("tool_name") == "bash"
                and (header := case_header(result))
            ):
                found[header[0]] = "tool_result"
            for case in CASE.findall(result):
                found.setdefault(case, "text")
        elif kind == EventType.DELTA or (kind == EventType.FINAL and "content" in row):
            part = row["content"]
            if kind == EventType.DELTA:
                deltas += part
            for case in CASE.findall(part):
                found.setdefault(case, "text")
    for case in CASE.findall(deltas):
        found.setdefault(case, "text")
    return found


class CaseFetch:
    def __init__(
        self,
        repo: Repo,
        source: CaseDataSource,
        max_s: int,
        retry: tuple[int, ...] = (5, 15, 45),
        poll_s: int = 10,
    ) -> None:
        self.repo, self.source, self.max_s, self.retry, self.poll_s = repo, source, max_s, retry, poll_s

    async def fetch(self, run: Row) -> None:
        run_id, cv = run["run_id"], run["conversation_id"]
        rows = await self.repo.query("SELECT * FROM run_cases WHERE run_id=? ORDER BY rowid", (run_id,))
        history = [e for e in await self.repo.events(conversation=cv) if e.run_id == run_id]
        first = next((e for e in history if e.type == EventType.STARTED), None)
        if not rows or not first:
            return
        root = first.data["span"]["id"]
        messages = await self.repo.query(
            "SELECT content FROM messages WHERE run_id=? AND role='assistant' ORDER BY rowid DESC LIMIT 1",
            (run_id,),
        )
        answer = messages[0]["content"] if messages else ""
        ready = []
        for item in rows:
            cid = item["case_id"]
            session = item["mcp_session_id"]
            runtime = item["runtime_session_id"]
            if item["fetch_status"] in ("fetched", "unreachable"):
                continue
            await self.repo.write(
                (
                    "UPDATE run_cases SET fetch_status='running' WHERE run_id=? AND case_id=?",
                    (run_id, cid),
                )
            )
            try:
                deadline = monotonic() + self.max_s
                delays = iter(self.retry)
                while True:
                    status = await self.source.status(cid, session, runtime)
                    if status == "completed":
                        break
                    if status is None and (delay := next(delays, None)) is not None:
                        await asyncio.sleep(delay)
                    elif status in ("queued", "running") and monotonic() < deadline:
                        await asyncio.sleep(min(self.poll_s, max(0, deadline - monotonic())))
                    else:
                        raise ValueError(
                            "案例未找到，可能与 Agent01 落在不同实例"
                            if status is None
                            else f"案例状态：{status}（未在期限内完成）"
                        )
                snapshot = await self.source.result(cid, session, runtime)
                detected = next(
                    e
                    for e in reversed(history)
                    if e.type == EventType.DETECTED and e.data.get("case_id") == cid
                )
                anchor_data = detected.data.get("anchor")
                anchor = Span.model_validate(anchor_data) if anchor_data else None
                placeholder = (
                    Span.model_validate(detected.data["placeholder"])
                    if detected.data.get("placeholder")
                    else None
                )
                case, steps = case_spans(
                    snapshot,
                    root,
                    anchor,
                    placeholder,
                    item["detected_by"] == "text",
                    int(now().timestamp() * 1000),
                )
                ready.append((snapshot, case, steps, build(run_id, snapshot, steps, answer)))
            except Exception as exc:  # noqa: BLE001 — surface failures at the async boundary
                data = {"case_id": cid, "message": str(exc)}
                await self.repo.emit(
                    event(run, EventType.UNREACHABLE, data, "mas_mcp", "error"),
                    (
                        "UPDATE run_cases SET fetch_status='unreachable' WHERE run_id=? AND case_id=?",
                        (run_id, cid),
                    ),
                )
        if ready:
            graph = merge([x[3] for x in ready])
            # Commit all fetched events and the immutable snapshot together; no partial graph survives a crash.
            stmts: list[Statement] = persist(run, graph)
            for snapshot, case, steps, _ in ready:
                stmts.extend(
                    (
                        "INSERT INTO case_steps VALUES (?,?,?) ON CONFLICT(case_id,step) DO UPDATE SET json=excluded.json",
                        (snapshot.case_id, step.step, step.model_dump_json()),
                    )
                    for step in snapshot.trace
                )
                stmts.append(
                    (
                        "UPDATE run_cases SET fetch_status='fetched',fetched_at=? WHERE run_id=? AND case_id=?",
                        (iso(), run_id, snapshot.case_id),
                    )
                )
                ev = event(
                    run,
                    EventType.FETCHED,
                    {
                        "snapshot": snapshot.model_dump(mode="json"),
                        "span": case.model_dump(),
                        "steps": [s.model_dump() for s in steps],
                    },
                    "mas_mcp",
                )
                stmts.append(
                    (
                        "INSERT INTO events(id,task_id,conversation_id,run_id,type,json) VALUES (?,?,?,?,?,?)",
                        (
                            ev.id,
                            ev.task_id,
                            ev.conversation_id,
                            ev.run_id,
                            ev.type,
                            ev.model_dump_json(),
                        ),
                    )
                )
            await self.repo.write(*stmts)
            # The final event is inserted in the same transaction above; wake live subscribers.
            await self.repo.notify()
