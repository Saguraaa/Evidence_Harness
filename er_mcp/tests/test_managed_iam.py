import json

import httpx
import pytest

from er_mcp.adapters.agents.managed_iam import ManagedIamAgent
from er_mcp.adapters.credentials import EnvAkSkProvider
from er_mcp.domain.models import Action
from harness.tests.fixtures import invoke_chat_official as official


@pytest.mark.parametrize("shape", ["ok", "error", "ask", "truncated", "missing", "timeout"])
def test_managed_official_stream(shape: str) -> None:
    session, request = "ER-123456789A-04", "request-1"
    answer = json.dumps({"claims": [{"text": "x" * 2400}]})
    delta = [
        official.delta(session, request, answer[:1800]),
        official.delta(session, request, answer[1800:]),
    ]
    good = [*delta, official.final(session, request, answer), official.final_marker(session, request)]
    packets = {
        "ok": [official.tool_call(session, request, "lookup", "tool-1", {}), *good],
        "error": [official.error(session, request, "failed")],
        "ask": [official.ask_user_question(session, request, [])],
        "truncated": [official.final(session, request, answer)],
        "missing": [official.delta(session, request, "{}"), official.final(session, request)],
        "timeout": [],
    }
    requests: list[httpx.Request] = []

    def reply(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        assert req.headers["X-Hw-Agentarts-Session-Id"] == session
        assert req.headers["X-Hw-Agentgateway-User-Id"] == "researcher"
        assert req.headers["X-Sdk-Content-Sha256"] == "UNSIGNED-PAYLOAD"
        assert req.headers["X-Security-Token"] == "fixture-token"
        assert req.headers["Authorization"].startswith("V11-HMAC-SHA256 ")
        assert "任务上下文：" in json.loads(req.content)["query"]
        if shape == "timeout":
            raise httpx.ReadTimeout("test")
        return httpx.Response(
            200,
            text="".join(official.frame_of(p) for p in packets[shape]),
            headers={"content-type": "text/event-stream"},
        )

    client = ManagedIamAgent(
        {"Agent04": "https://test.invalid/invoke"},
        EnvAkSkProvider("test-ak", "test-sk", "fixture-token"),
        "cn-southwest-2",
        "researcher",
        1,
        transport=httpx.MockTransport(reply),
    )
    result = client.invoke(Action.DECOMPOSE_CLAIMS, {"task": {"case_id": "ER-123456789A"}})
    assert len(requests) == 1
    assert result.success == (shape == "ok")
    if result.success:
        assert len(result.data["claims"][0]["text"]) == 2400
        assert result.observability["request_id"] == request
        assert result.observability["http_status"] == 200
        assert result.observability["final_mode"] == "patch_segment"
        assert result.observability["tools"][0]["name"] == "lookup"
    else:
        expected = {
            "error": "chat.error",
            "ask": "chat.ask_user_question",
            "truncated": "JSON",
            "missing": "claims",
            "timeout": "超时",
        }
        assert expected[shape] in (result.error or "")
