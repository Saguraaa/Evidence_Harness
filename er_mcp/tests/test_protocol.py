from pathlib import Path
from threading import Event

from fastapi.testclient import TestClient
from pydantic import SecretStr

from er_mcp.protocol.server import create_app
from er_mcp.settings import Settings


def test_mcp_list_auth_session_and_legacy_shapes(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            er_agent_mode="mock",
            er_mcp_api_key=SecretStr("test"),
            er_mcp_store_url=f"sqlite:///{tmp_path / 'cases.db'}",
        )
    )
    accept = "application/json, text/event-stream"
    headers = {"Accept": accept, "Authorization": "Bearer test", "Mcp-Session-Id": "unused"}
    with TestClient(app) as client:

        def send(method: str, params: dict | None = None, request_headers: dict | None = None):
            return client.post(
                "/mcp",
                headers=headers if request_headers is None else request_headers,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            )

        assert send("tools/list", request_headers={"Accept": accept}).status_code == 401
        assert (
            send("tools/list", request_headers={**headers, "Accept": "application/json"}).status_code
            == 406
        )
        assert client.get("/ping").json() == {"status": "Healthy"}
        tools = send("tools/list").json()["result"]["tools"]
        assert {t["name"] for t in tools} == {
            "run_eviroute_case",
            "get_case_status",
            "get_case_result",
            "get_evidence_detail",
            "get_execution_trace",
            "start_case",
            "wait_case",
            "get_case_events",
            "get_server_info",
        }
        assert all(t["inputSchema"]["type"] == "object" for t in tools)
        result = send(
            "tools/call", {"name": "get_case_status", "arguments": {"case_id": "none"}}
        ).json()["result"]
        assert result["structuredContent"] == {"found": False, "case_id": "none"}
        report = send(
            "tools/call", {"name": "run_eviroute_case", "arguments": {"question": "q"}}
        ).json()["result"]["structuredContent"]
        assert report["status"] == "completed"
        result = send(
            "tools/call", {"name": "get_case_result", "arguments": {"case_id": report["case_id"]}}
        ).json()["result"]["structuredContent"]
        assert result == {
            "found": True,
            "case_id": report["case_id"],
            "status": "completed",
            "result": report,
        }


def test_tool_exception_logs_safe_stack_but_returns_generic_error(tmp_path: Path, monkeypatch, caplog):
    from er_mcp.application.cases import CaseService

    def broken_tool(self, case_id):
        raise RuntimeError("fixture-secret-never-expose")

    monkeypatch.setattr(CaseService, "get_status", broken_tool)
    app = create_app(
        Settings(er_agent_mode="mock", er_mcp_store_url=f"sqlite:///{tmp_path / 'cases.db'}")
    )
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_case_status", "arguments": {"case_id": "none"}},
            },
        )
    assert response.json()["result"]["content"] == [{"type": "text", "text": "Tool execution failed"}]
    assert "RuntimeError" in caplog.text and "in broken_tool" in caplog.text
    assert "fixture-secret-never-expose" not in caplog.text + response.text


def test_ping_and_server_info_track_an_active_worker(tmp_path: Path, monkeypatch) -> None:
    from er_mcp.adapters.agents.mock import MockAgentAdapter

    entered, release = Event(), Event()
    invoke = MockAgentAdapter.invoke

    def blocked(self, action, context):
        entered.set()
        assert release.wait(10)
        return invoke(self, action, context)

    monkeypatch.setattr(MockAgentAdapter, "invoke", blocked)
    app = create_app(
        Settings(er_agent_mode="mock", er_mcp_store_url=f"sqlite:///{tmp_path / 'cases.db'}")
    )
    with TestClient(app) as client:

        def call(name, **args):
            return client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                },
            ).json()["result"]["structuredContent"]

        try:
            before = call("get_server_info")
            assert set(before) == {"instance_id", "started_at", "running_cases"}
            assert before["running_cases"] == 0 and not entered.is_set()
            case = call("start_case", question="test")
            assert entered.wait(3)
            ping = client.get("/ping")
            assert ping.status_code == 200 and ping.json() == {"status": "HealthyBusy"}
            assert call("get_server_info") == {**before, "running_cases": 1}
            release.set()
            while call("wait_case", case_id=case["case_id"], timeout_s=1)["status"] == "running":
                pass
        finally:
            release.set()
    with TestClient(app) as client:
        assert client.get("/ping").json() == {"status": "Healthy"}
        assert call("get_server_info")["instance_id"] != before["instance_id"]
