import asyncio
import json
from collections.abc import AsyncIterator

import httpx

from contracts import ErrorCode
from harness.ports import DomainError, Row
from harness.settings import Settings

from .vendor.apig_sdk import signer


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


async def frames(lines: AsyncIterator[str]) -> AsyncIterator[tuple[str, Row]]:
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


class V11Signer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def sign(self, url: str, headers: dict[str, str], body: str) -> dict[str, str]:
        return await asyncio.to_thread(self._sign, url, headers, body)

    def _sign(self, url: str, headers: dict[str, str], body: str) -> dict[str, str]:
        s = self.settings
        if not url or not s.huaweicloud_sdk_ak or not s.huaweicloud_sdk_sk:
            raise DomainError(ErrorCode.CONFIG, "缺少 URL 或华为云 AK/SK")
        sig = signer.Signer(algorithm="V11-HMAC-SHA256", region_id=s.agentarts_region)
        sig.Key, sig.Secret = s.huaweicloud_sdk_ak, s.huaweicloud_sdk_sk
        request = signer.HttpRequest(
            "POST", url, {**headers, "X-Sdk-Content-Sha256": "UNSIGNED-PAYLOAD"}, body
        )
        sig.Sign(request)
        return request.headers


class InvokeChatClient:
    def __init__(self, url: str, auth: V11Signer | None) -> None:
        self.url, self.auth = url, auth

    async def stream(self, session: str, user: str, body: Row) -> AsyncIterator[tuple[str, Row]]:
        raw = json.dumps(body, ensure_ascii=False)
        headers = {
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
            "X-Hw-Agentarts-Session-Id": session,
            "X-Hw-Agentgateway-User-Id": user,
        }
        if self.auth:
            headers = await self.auth.sign(self.url, headers, raw)
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=15), trust_env=False) as client:  # noqa: SIM117 — the stream depends on this client
            async with client.stream(
                "POST", self.url, headers=headers, content=raw.encode()
            ) as response:
                if response.is_error:
                    raise DomainError(
                        ErrorCode.EXTERNAL,
                        f"Agent01 HTTP {response.status_code}: {(await response.aread()).decode(errors='replace')[:600]}",
                    )
                if "text/event-stream" not in response.headers.get("content-type", ""):
                    raise DomainError(ErrorCode.EXTERNAL, "Agent01 未返回 SSE")
                async for name, payload in frames(response.aiter_lines()):
                    yield name, payload


class FakeAgent01Client(InvokeChatClient):
    def __init__(self, url: str) -> None:
        super().__init__(url, None)
