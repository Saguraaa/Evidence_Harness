import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

SCRIPT = Path(__file__).resolve().parents[2] / "skills/evidenceroute/scripts/er_case.py"
CASE = "ER-0123456789"


def test_skill_run_status_result_session_and_auth() -> None:
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            p = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = p["method"]
            tool = p["params"].get("name")
            seen.append(
                (
                    method,
                    tool,
                    self.headers.get("Authorization"),
                    self.headers.get("X-API-Key"),
                    self.headers.get("Mcp-Session-Id"),
                    self.headers.get("X-Hw-Agentarts-Session-Id"),
                )
            )
            if "id" not in p:
                self.send_response(202)
                self.end_headers()
                return
            self.send_response(200)
            if method == "initialize":
                self.send_header("Mcp-Session-Id", "fixture-session")
                result = {}
            else:
                payload = {
                    "case_id": CASE,
                    "found": True,
                    "status": "queued" if tool == "start_case" else "completed",
                }
                if tool == "get_case_result":
                    payload["result"] = {
                        "decision": "CONDITIONALLY_APPLICABLE",
                        "summary": "local-test-key",
                    }
                result = (
                    {"content": [{"text": json.dumps(payload)}]}
                    if tool == "get_case_result"
                    else {"structuredContent": payload}
                )
            packet = json.dumps({"jsonrpc": "2.0", "id": p["id"], "result": result})
            if tool == "wait_case":
                self.send_header("Content-Type", "text/event-stream")
                packet = f"event: message\ndata: {packet}\n\n"
            else:
                self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(packet.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = dict(
            os.environ,
            ER_MCP_URL=f"http://127.0.0.1:{server.server_port}/mcp",
            ER_MCP_API_KEY="local-test-key",
        )
        try:

            def cli(*args):
                return subprocess.run(
                    [sys.executable, SCRIPT, *args],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                    timeout=10,
                ).stdout

            output = cli("run", "--question", "q")
            assert output.startswith(f'{{"tool":"run_eviroute_case","case_id":"{CASE}"')
            first, terminal, report = output.split("\n", 2)
            summary = json.loads(first)
            runtime = summary["runtime_session_id"]
            assert re.fullmatch(r"erc-[0-9a-f]{32}", runtime)
            assert summary["status"] == "running"
            assert summary["mcp_session_id"] == "fixture-session"
            assert json.loads(terminal)["status"] == "completed"
            assert json.loads(report)["result"]["decision"] == "CONDITIONALLY_APPLICABLE"
            assert "local-test-key" not in output
            assert [m[1] for m in seen if m[1]] == ["start_case", "wait_case", "get_case_result"]
            for cmd in ("status", "result", "trace", "evidence", "wait"):
                mark = len(seen)
                args = ("--evidence-id", "E1") if cmd == "evidence" else ()
                cli(
                    cmd,
                    "--case-id",
                    CASE,
                    "--runtime-session",
                    runtime,
                    "--mcp-session",
                    "fixture-session",
                    *args,
                )
                assert all(m[4] == "fixture-session" for m in seen[mark:])
            assert seen[0][4] is None
            assert all(m[5] == runtime for m in seen)
            assert all(
                m[2:4] == ("Bearer local-test-key", None) and m[4] == "fixture-session" for m in seen[1:]
            )
        finally:
            server.shutdown()
            thread.join()


def test_skill_without_config_exits_two(tmp_path: Path) -> None:
    script = tmp_path / "scripts" / SCRIPT.name
    script.parent.mkdir()
    script.write_bytes(SCRIPT.read_bytes())
    env = {k: v for k, v in os.environ.items() if k not in ("ER_MCP_URL", "ER_MCP_API_KEY")}
    result = subprocess.run(
        [sys.executable, script, "status", "--case-id", CASE, "--runtime-session", "erc-fixture"],
        env=env,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 2 and not result.stdout
    assert json.loads(result.stderr)["error"] == "config"
