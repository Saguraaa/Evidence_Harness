import json
from typing import Any

from ulid import ULID

from contracts import ErrorCode, Event, EventType, now
from harness.ports import DomainError, Repo, Row


class MalformedEvent(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.EXTERNAL, message)


def need(row: Row, kind: type | tuple[type, ...], *path: str) -> Any:
    """Read a required field of an official Agent01 event; a missing or mistyped field is an error."""
    value: Any = row
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise MalformedEvent(f"缺少字段 {'.'.join(path)}")
        value = value[key]
    if not isinstance(value, kind):
        raise MalformedEvent(f"字段 {'.'.join(path)} 类型错误")
    return value


def tool_arguments(call: Row) -> Row:
    raw = need(call, str, "arguments")
    try:
        args = json.loads(raw)
    except (ValueError, RecursionError):
        raise MalformedEvent("tool_call.arguments 不是 JSON 对象字符串") from None
    if not isinstance(args, dict):
        raise MalformedEvent("tool_call.arguments 解码后不是对象")
    return args


def ident(prefix: str) -> str:
    return f"{prefix}_{ULID()}"


async def one(repo: Repo, sql: str, *args: str) -> Row:
    rows = await repo.query(sql, args)
    if not rows:
        raise DomainError(ErrorCode.NOT_FOUND, "记录不存在")
    return rows[0]


def event(
    run: Row, kind: EventType, data: Row, source: str = "local", status: str | None = None
) -> Event:
    time = now()
    span = data.get("span") or {}
    return Event.model_validate(
        {
            "id": ident("ev"),
            "task_id": run["task_id"],
            "conversation_id": run["conversation_id"],
            "run_id": run["run_id"],
            "source": source,
            "type": kind,
            "created_at": time.isoformat(timespec="milliseconds"),
            "timestamp_ms": int(time.timestamp() * 1000),
            "span_id": span.get("id"),
            "parent_span_id": span.get("parent_span_id"),
            "relation": span.get("relation", "observed"),
            "queued_at": span.get("queued_at"),
            "started_at": span.get("started_at"),
            "ended_at": span.get("ended_at"),
            "status": status or span.get("status"),
            "data": data,
        }
    )
