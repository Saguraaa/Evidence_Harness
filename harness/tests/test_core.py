from harness.events.redact import redact
from harness.services.case_fetch import case_header, detect_cases
from harness.tests.fixtures import invoke_chat_official as official


def test_large_probe_wire_template() -> None:
    # Independent golden wire sample: only dynamic path, size and padding anonymized.
    header = '{"tool":"run_eviroute_case","case_id":"ER-0000000000","status":"running","mcp_session_id":null,"runtime_session_id":"erc-template-only"}'
    wire = (
        "success=True data={'content': '<persisted-output>\\nOutput too large (65.2KB). "
        "Full output saved to: /tmp/example.txt\\n\\nPreview (first 2KB):\\n"
        + header
        + "\\nXXX\\n...\\n</persisted-output>'} error=None"
    )
    assert case_header(wire) == ("ER-0000000000", None, "erc-template-only")
    assert case_header(header) is None
    assert case_header(wire.replace("success=True", "success=False")) is None
    assert case_header(wire.replace("Preview (first 2KB):", "Other:")) is None
    assert case_header(wire.replace(header, "not a receipt\\n" + header)) is None
    assert case_header(wire.replace("erc-template-only", "invalid session")) is None
    assert case_header(wire.replace("run_eviroute_case", "get_case_result")) is None


def test_detection_prefers_paired_bash_and_reads_truncated_output() -> None:
    cid = "ER-0A1B2C3D4E"
    report = (
        '{"tool":"run_eviroute_case","status":"running","case_id":"ER-0A1B2C3D4E","mcp_session_id":"session-1","runtime_session_id":"erc-fixture"}\n'
        + "x" * 9000
    )
    call = official.tool_call(
        "s", "r", "bash", "t1", {"command": "python3 '/skill/er_case.py' run --question q"}
    )
    result = official.tool_result("s", "r", "bash", "t1", official.persisted_bash_result(report))
    assert "Preview (first 2KB)" in result["result"]
    assert case_header(result["result"]) == (cid, "session-1", "erc-fixture")
    assert detect_cases([("chat.tool_call", call), ("chat.tool_result", result)]) == {cid: "tool_result"}
    assert detect_cases([("chat.tool_result", result)]) == {cid: "text"}
    import json

    assert isinstance(call["tool_call"]["arguments"], str)
    call["tool_call"]["arguments"] = json.dumps({"command": "echo example"})
    assert detect_cases([("chat.tool_call", call), ("chat.tool_result", result)]) == {cid: "text"}


def test_tool_arguments_require_encoded_object() -> None:
    import pytest

    from harness.services.common import MalformedEvent, tool_arguments

    assert tool_arguments({"arguments": '{"command":"echo ok"}'}) == {"command": "echo ok"}
    for invalid in ({"command": "old shape"}, "[]", "not JSON", "null"):
        with pytest.raises(MalformedEvent):
            tool_arguments({"arguments": invalid})


def test_detection_handles_split_text_deltas() -> None:
    assert detect_cases(
        [
            ("chat.delta", official.delta("s", "r", "ER-ABC")),
            ("chat.delta", official.delta("s", "r", "DEF7890")),
        ]
    ) == {"ER-ABCDEF7890": "text"}


def test_redacts_nested_secrets_paths_and_long_text() -> None:
    assert redact(
        {"nested": {"api_key": "private"}, "path": "C:/work/test/a", "text": "a" * 5000}, "C:/work/test"
    ) == {
        "nested": {"api_key": "***"},
        "path": "<workspace>/a",
        "text": "a" * 4096 + "…",
    }


def test_mcp_fetch_uses_only_bearer_and_reuses_session(monkeypatch) -> None:
    import asyncio
    import json

    import httpx

    from harness.adapters.mas_mcp.mas_mcp_case_source import MasMcpCaseSource

    async_client = httpx.AsyncClient
    seen = []

    def handle(request):
        p = json.loads(request.content)
        seen.append(p["method"])
        assert request.headers["Authorization"] == "Bearer test-key"
        assert "X-API-Key" not in request.headers
        assert request.headers["X-Hw-Agentarts-Session-Id"] == "erc-fixture"
        assert request.headers["Mcp-Session-Id"] == "skill-session"
        if "id" not in p:
            return httpx.Response(202)
        tool = p["params"].get("name")
        assert not tool or tool == "get_case_status"
        result = {"structuredContent": {"found": True, "status": "completed"}} if tool else {}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": p["id"], "result": result})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: async_client(transport=httpx.MockTransport(handle), **kw)
    )
    source = MasMcpCaseSource("http://127.0.0.1/mcp", "test-key")
    assert asyncio.run(source.status("ER-0123456789", "skill-session", "erc-fixture")) == "completed"
    assert seen == ["initialize", "notifications/initialized", "tools/call"]
