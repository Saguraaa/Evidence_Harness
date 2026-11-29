import json
from collections.abc import AsyncGenerator, Callable
from typing import Any

import httpx

from contracts import ErrorCode
from contracts.errors import DomainError

from .signing import V11Signer
from .sse import frames


class InvokeChatClient:
    def __init__(
        self,
        url: str,
        auth: V11Signer | None,
        *,
        timeout_s: float = 180,
        transport: httpx.AsyncBaseTransport | None = None,
        include_error_body: bool = True,
        on_status: Callable[[int], None] | None = None,
    ) -> None:
        self.url, self.auth = url, auth
        self.timeout_s, self.transport = timeout_s, transport
        self.include_error_body = include_error_body
        self.on_status = on_status

    async def stream(
        self, session: str, user: str, body: dict[str, Any]
    ) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
        raw = json.dumps(body, ensure_ascii=False)
        headers = {
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
            "X-Hw-Agentarts-Session-Id": session,
            "X-Hw-Agentgateway-User-Id": user,
        }
        if self.auth:
            headers = await self.auth.sign(self.url, headers, raw)
        async with httpx.AsyncClient(  # noqa: SIM117
            timeout=httpx.Timeout(self.timeout_s, connect=min(15, self.timeout_s)),
            trust_env=False,
            transport=self.transport,
        ) as client:
            async with client.stream(
                "POST", self.url, headers=headers, content=raw.encode()
            ) as response:
                if self.on_status:
                    self.on_status(response.status_code)
                if response.is_error or (self.on_status and response.status_code != 200):
                    detail = (
                        (await response.aread()).decode(errors="replace")[:600]
                        if self.include_error_body
                        else ""
                    )
                    raise DomainError(
                        ErrorCode.EXTERNAL,
                        f"Agent01 HTTP {response.status_code}: {detail}",
                    )
                if "text/event-stream" not in response.headers.get("content-type", ""):
                    raise DomainError(ErrorCode.EXTERNAL, "Agent01 未返回 SSE")
                async for name, payload in frames(response.aiter_lines()):
                    yield name, payload
