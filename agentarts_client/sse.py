import json
from collections.abc import AsyncIterator
from typing import Any

from contracts import ErrorCode
from contracts.errors import DomainError


async def sse(lines: AsyncIterator[str]) -> AsyncIterator[tuple[str | None, str]]:
    """Split an SSE stream into (event name or None, data). Comment lines are ignored per the SSE spec."""
    event: str | None = None
    data: list[str] = []
    async for line in lines:
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = None, []
        elif line.startswith("event:"):
            event = line[6:].lstrip(" ")
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
    if data:
        yield event, "\n".join(data)


async def frames(lines: AsyncIterator[str]) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Official InvokeChat events: the name is the `event:` line, else data.event_type; data is a JSON object."""
    async for name, data in sse(lines):
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as exc:
            raise DomainError(ErrorCode.EXTERNAL, f"Agent01 SSE data 不是 JSON：{data[:200]}") from exc
        if not isinstance(payload, dict):
            raise DomainError(ErrorCode.EXTERNAL, f"Agent01 SSE data 不是 JSON 对象：{data[:200]}")
        name = name or payload.get("event_type")
        if not isinstance(name, str) or not name:
            raise DomainError(ErrorCode.EXTERNAL, f"Agent01 SSE 帧没有事件名：{data[:200]}")
        yield name, payload
