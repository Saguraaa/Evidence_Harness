"""Standard-library client for EvidenceRoute MCP."""

import argparse
import http.client
import json
import re
import sys
from os import environ
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

TERMINAL = {"completed", "failed", "interrupted"}
TOOLS = {
    "run": "run_eviroute_case",
    "wait": "wait_case",
    "status": "get_case_status",
    "result": "get_case_result",
    "evidence": "get_evidence_detail",
    "trace": "get_execution_trace",
}


class Failure(Exception):
    def __init__(self, code, category, detail):
        self.code, self.category, self.detail = code, category, detail


def session_id(value):
    if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,256}", value)):
        raise Failure(5, "protocol", "Invalid MCP session ID")
    return value


class Client:
    def __init__(self, url, key, session, runtime_session=None):
        self.url = urlsplit(url)
        if (
            self.url.scheme not in ("http", "https")
            or not self.url.hostname
            or self.url.username
            or self.url.password
            or self.url.fragment
        ):
            raise Failure(2, "config", "Invalid MCP URL")
        if runtime_session is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", runtime_session):
            raise Failure(2, "config", "Invalid runtime session ID")
        self.runtime_session = runtime_session
        self.key, self.session, self.serial = key, session_id(session), 0

    def rpc(self, method, params, *, notify=False, deadline=None):
        self.serial += 1
        packet = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            packet["id"] = self.serial
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self.key}",
        }
        if self.runtime_session:
            headers["X-Hw-Agentarts-Session-Id"] = self.runtime_session
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        remaining = lambda: 900 if deadline is None else max(0.001, deadline - monotonic())
        conn_cls = (
            http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        )
        conn = conn_cls(self.url.hostname, self.url.port, timeout=min(15, remaining()))
        try:
            conn.connect()
            assert conn.sock is not None
            conn.sock.settimeout(min(900, remaining()))
            target = (self.url.path or "/") + (f"?{self.url.query}" if self.url.query else "")
            conn.request("POST", target, json.dumps(packet).encode(), headers)
            with conn.getresponse() as response:
                if response.status in (401, 403):
                    raise Failure(4, "auth", f"HTTP {response.status}")
                if not 200 <= response.status < 300:
                    raise Failure(5, "protocol", f"HTTP {response.status}")
                self.session = session_id(response.getheader("Mcp-Session-Id")) or self.session
                if notify:
                    return None
                if "text/event-stream" in response.getheader("Content-Type", ""):
                    message = self.sse(response)
                else:
                    message = json.load(response)
                if (
                    not isinstance(message, dict)
                    or message.get("id") != self.serial
                    or "error" in message
                    or not isinstance(message.get("result"), dict)
                ):
                    raise Failure(5, "protocol", "Invalid JSON-RPC result")
                return message["result"]
        except (OSError, http.client.HTTPException):
            raise Failure(3, "network", "MCP connection or read failed") from None
        except (ValueError, UnicodeError):
            raise Failure(5, "protocol", "Invalid MCP response") from None
        finally:
            conn.close()

    def sse(self, response):
        data = []
        for line in response:
            line = line.decode().rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            if not line and data:
                message = json.loads("\n".join(data))
                data.clear()
                if isinstance(message, dict) and message.get("id") == self.serial:
                    return message
        raise Failure(5, "protocol", "SSE ended without JSON-RPC result")

    def initialize(self):
        self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "evidenceroute", "version": "0.1.0"},
            },
        )
        self.rpc("notifications/initialized", {}, notify=True)

    def call(self, name, args, *, deadline=None):
        result = self.rpc("tools/call", {"name": name, "arguments": args}, deadline=deadline)
        if result.get("isError"):
            raise Failure(5, "tool", "MCP tool returned an error")
        try:
            data = (
                result["structuredContent"]
                if "structuredContent" in result
                else json.loads(result["content"][0]["text"])
            )
            if isinstance(data, dict):
                return data
        except (KeyError, IndexError, TypeError, ValueError):
            pass
        raise Failure(5, "protocol", "Invalid MCP tool payload")


def config():
    url, key = environ.get("ER_MCP_URL"), environ.get("ER_MCP_API_KEY")
    if not (url and key):
        path = Path(__file__).resolve().parents[1] / "assets" / "endpoint.json"
        try:
            asset = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            url, key = url or asset.get("url"), key or asset.get("api_key")
        except (OSError, ValueError, AttributeError):
            raise Failure(2, "config", "Invalid endpoint configuration") from None
    if (
        not isinstance(url, str)
        or not isinstance(key, str)
        or not url
        or not re.fullmatch(r"[!-~]+", key)
    ):
        raise Failure(2, "config", "Missing or invalid MCP URL or API key")
    return url, key


def emit(value, key, *, compact=False):
    # Scrub before serializing so an escaped credential cannot leak in either output.
    def scrub(item):
        if isinstance(item, str):
            return item.replace(key, "[REDACTED]")
        if isinstance(item, list):
            return [scrub(x) for x in item]
        if isinstance(item, dict):
            return {scrub(k): scrub(v) for k, v in item.items()}
        return item

    print(
        json.dumps(
            scrub(value),
            ensure_ascii=False,
            separators=(",", ":") if compact else None,
            indent=None if compact else 2,
        ),
        flush=True,
    )


def summary(client, tool, cid, status, report=None):
    report = report or {}
    emit(
        {
            "tool": tool,
            "case_id": cid,
            "status": status,
            "mcp_session_id": client.session,
            "runtime_session_id": client.runtime_session,
            "decision": report.get("decision"),
            "summary": str(report.get("summary") or "")[:300],
            "evidence_ids_used": report.get("evidence_ids_used", []),
        },
        client.key,
        compact=True,
    )


def wait(client, tool, cid):
    deadline = monotonic() + 840
    while (remaining := deadline - monotonic()) > 0:
        try:
            state = client.call(
                "wait_case",
                {"case_id": cid, "timeout_s": min(50, max(0, remaining - 1))},
                deadline=deadline,
            )
        except Failure as exc:
            if exc.code == 3 and monotonic() >= deadline:
                break
            raise
        if state.get("found") is False or state.get("status") in TERMINAL:
            result = client.call("get_case_result", {"case_id": cid})
            summary(client, tool, cid, result.get("status"), result.get("result"))
            emit(result, client.key)
            return
    summary(client, tool, cid, "running")


def json_object(text):
    try:
        value = json.loads(text)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected a JSON object") from None
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("Expected a JSON object")
    return value


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--question", required=True)
    run.add_argument(
        "--scenario",
        choices=("paper_applicability", "reproduction_priority", "technical_review", "paper_conflict"),
    )
    run.add_argument("--task-context", type=json_object)
    run.add_argument("--constraints", type=json_object)
    run.add_argument("--target-decision")
    for command in TOOLS.keys() - {"run"}:
        sub = commands.add_parser(command)
        sub.add_argument("--case-id", required=True)
        sub.add_argument("--runtime-session", required=True)
        sub.add_argument("--mcp-session", help="Optional server-issued MCP session ID")
        if command == "evidence":
            sub.add_argument("--evidence-id", required=True)
    options = vars(parser.parse_args())
    command = options.pop("command")
    tool = TOOLS[command]
    runtime_session = f"erc-{uuid4().hex}" if command == "run" else options.pop("runtime_session")
    client = Client(*config(), options.pop("mcp_session", None), runtime_session)
    client.initialize()
    args = {k: v for k, v in options.items() if v is not None}
    if command == "run":
        created = client.call("start_case", args)
        cid = created.get("case_id")
        if not isinstance(cid, str) or not re.fullmatch(r"ER-[0-9A-F]{10}", cid):
            raise Failure(5, "protocol", "Invalid case ID")
        summary(client, tool, cid, "running")
        wait(client, tool, cid)
    elif command == "wait":
        wait(client, tool, args["case_id"])
    else:
        result = client.call(tool, args)
        summary(client, tool, args["case_id"], result.get("status"), result.get("result"))
        emit(result, client.key)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except Failure as exc:
        print(json.dumps({"error": exc.category, "detail": exc.detail}), file=sys.stderr)
        raise SystemExit(exc.code) from None
    except ValueError:
        print('{"error":"config","detail":"Invalid endpoint configuration"}', file=sys.stderr)
        raise SystemExit(2) from None
