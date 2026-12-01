import json
from uuid import uuid4

import httpx

from agentarts_client.sse import sse
from contracts import CaseSnapshot, ErrorCode, Step
from harness.ports import DomainError, Row


class MasMcpCaseSource:
    def __init__(self, url: str, key: str) -> None:
        self.url, self.key = url, key

    async def call(
        self,
        name: str,
        arguments: Row,
        mcp_session_id: str | None = None,
        runtime_session_id: str | None = None,
    ) -> Row:
        if not self.url:
            raise DomainError(ErrorCode.CONFIG, "缺少 MAS_MCP_URL")
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.key}",
        }
        if runtime_session_id:
            headers["X-Hw-Agentarts-Session-Id"] = runtime_session_id
        if mcp_session_id:
            headers["Mcp-Session-Id"] = mcp_session_id
        async with httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=15), trust_env=False) as client:

            async def rpc(method: str, params: Row, notify: bool = False) -> Row:
                ident = uuid4().hex
                envelope = {"jsonrpc": "2.0", "method": method, "params": params}
                if not notify:
                    envelope["id"] = ident
                body = json.dumps(envelope, ensure_ascii=False)
                async with client.stream(
                    "POST", self.url, headers=headers, content=body.encode()
                ) as response:
                    response.raise_for_status()
                    if session := response.headers.get("Mcp-Session-Id"):
                        headers["Mcp-Session-Id"] = session
                    if notify:
                        return {}
                    if "text/event-stream" in response.headers.get("content-type", ""):
                        async for _, data in sse(response.aiter_lines()):
                            msg = json.loads(data or "{}")
                            if msg.get("id") == ident:
                                return self.unwrap(msg)
                        raise DomainError(ErrorCode.EXTERNAL, "MCP 未返回工具结果")
                    return self.unwrap(json.loads(await response.aread()))

            await rpc(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "EvidenceHarness", "version": "0.1"},
                },
            )
            await rpc("notifications/initialized", {}, True)
            result = await rpc("tools/call", {"name": name, "arguments": arguments})
            if result.get("isError"):
                raise DomainError(ErrorCode.EXTERNAL, "MCP 工具调用失败")
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    @staticmethod
    def unwrap(message: Row) -> Row:
        if "error" in message:
            raise DomainError(ErrorCode.EXTERNAL, "MCP JSON-RPC 调用失败")
        return message["result"]

    async def status(
        self, case_id: str, mcp_session_id: str | None = None, runtime_session_id: str | None = None
    ) -> str | None:
        record = await self.call(
            "get_case_status", {"case_id": case_id}, mcp_session_id, runtime_session_id
        )
        return record["status"] if record["found"] else None

    async def result(
        self, case_id: str, mcp_session_id: str | None = None, runtime_session_id: str | None = None
    ) -> CaseSnapshot:
        record = await self.call(
            "get_case_result", {"case_id": case_id}, mcp_session_id, runtime_session_id
        )
        return normalize(case_id, record["result"])


def normalize(case_id: str, result: Row) -> CaseSnapshot:
    trace = [Step.model_validate({**row, "details": row}) for row in result["execution_trace"]]
    return CaseSnapshot(
        case_id=case_id,
        scenario=result["scenario"],
        trace=trace,
        state=result["state"],
        claims=result["claims"],
        evidence=result["evidence_ledger"]["evidence"],
        conflicts=result["conflict_analysis"],
        evidence_ids_used=result["evidence_ids_used"],
        budget=result["budget_statistics"],
    )


class FakeCaseDataSource(MasMcpCaseSource):
    def __init__(self, url: str) -> None:
        super().__init__(url, "dev-key")
