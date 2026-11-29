import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from contracts import ErrorCode
from contracts.errors import DomainError

from .signing import V11Signer
from .sse import frames


class InvokeChatClient:
    def __init__(self, url: str, auth: V11Signer | None) -> None:
        self.url, self.auth = url, auth

    async def stream(
        self, session: str, user: str, body: dict[str, Any]
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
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
