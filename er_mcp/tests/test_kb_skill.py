"""Offline contract tests: synthetic text, actual workflow event/output shape."""

import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "skills/er-kb-retrieval/scripts/retrieve.py"
KB = "0f6fa7feb8b54c758415afcecbfbee7a"
ROW = {
    "document_name": "synthetic-paper.pdf",
    "subtitle": "3.1 Roles",
    "content": "Synthetic quotation, not a real paper.",
    "score": 0.6621094,
    "knowledge_base_id": KB,
    "file_id": "synthetic-file",
    "knowledge_base_type": "internal",
}


@pytest.fixture
def cli():
    spec = importlib.util.spec_from_file_location("kb_retrieve", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def packet(rows=None, desc="succeeded"):
    return {
        "event": "workflow_finished",
        "data": {
            "status": {"code": 1, "desc": desc},
            "outputs": {
                "responseContent": "Display text must not be parsed as evidence",
                "user_fields": {"output_list": [copy.deepcopy(ROW)] if rows is None else rows},
            },
        },
    }


def stream(payload, explicit=False):
    # 2026-12-03 observed: no event: lines; event is inside JSON data.
    events = [{"event": "workflow_started"}]
    events += [{"event": "message", "data": {"content": "ignored"}}] * 4
    events += [payload, {"event": "end"}]
    return "".join(
        (f"event: {e['event']}\n" if explicit else "") + "data: " + json.dumps(e) + "\n\n"
        for e in events
    ).encode()


@pytest.mark.parametrize("explicit", [False, True])
def test_structured_success_preserves_provenance(cli, explicit):
    result = cli.parse_stream(stream(packet(), explicit))
    assert result == {"status": "ok", "verification_status": "unverified", "matches": [ROW]}
    assert "page" not in result["matches"][0]


def test_empty_is_success_not_failure(cli):
    assert cli.parse_stream(stream(packet([]))) == {
        "status": "empty",
        "verification_status": "unverified",
        "matches": [],
    }


@pytest.mark.parametrize("desc", ["waiting", "failed", "interrupted"])
def test_non_success_status(cli, desc):
    with pytest.raises(cli.Failure, match="workflow"):
        cli.parse_stream(stream(packet(desc=desc)))


@pytest.mark.parametrize(
    "change", ["missing", "string", "bool_score", "wrong_kb", "missing_file", "nan"]
)
def test_invalid_output_fails_closed(cli, change):
    value = packet()
    fields = value["data"]["outputs"]["user_fields"]
    if change == "missing":
        del fields["output_list"]
    elif change == "string":
        fields["output_list"] = str([ROW])
    elif change == "bool_score":
        fields["output_list"][0]["score"] = True
    elif change == "wrong_kb":
        fields["output_list"][0]["knowledge_base_id"] = "unexpected-kb"
    elif change == "missing_file":
        del fields["output_list"][0]["file_id"]
    else:
        fields["output_list"][0]["score"] = float("nan")
    with pytest.raises(cli.Failure, match="protocol"):
        cli.parse_stream(stream(value))


@pytest.mark.parametrize("body", [b"data: nope\n\n", b'data: {"event":"end"}\n\n', b"data: []\n\n"])
def test_broken_or_incomplete_stream(cli, body):
    with pytest.raises(cli.Failure, match="protocol"):
        cli.parse_stream(body)


@pytest.mark.parametrize(
    "http_status,category",
    [(401, "authentication"), (403, "authentication"), (302, "http"), (500, "http"), (200, None)],
)
def test_cli_http_single_post_and_secret_safety(http_status, category):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            seen.append(
                (dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            )
            self.send_response(http_status)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Location", "/never-follow")
            self.end_headers()
            self.wfile.write(stream(packet()) if http_status == 200 else b"secret-test-key")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--query", "A query with 'quotes' 中文"],
                check=False,
                env=dict(
                    os.environ,
                    ER_KB_WORKFLOW_URL=f"http://127.0.0.1:{server.server_port}/invocations",
                    ER_KB_WORKFLOW_API_KEY="secret-test-key",
                ),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
        finally:
            server.shutdown()
            thread.join()
    assert len(seen) == 1
    headers, body = seen[0]
    assert headers["Authorization"] == "Bearer secret-test-key"
    assert "X-API-Key" not in headers
    assert re.fullmatch(r"erkb-[0-9a-f]{32}", headers["X-Hw-Agentarts-Session-Id"])
    assert body == {"inputs": {"query": "A query with 'quotes' 中文"}}
    assert "secret-test-key" not in result.stdout + result.stderr
    assert headers["X-Hw-Agentarts-Session-Id"] not in result.stdout + result.stderr
    if category:
        assert result.returncode != 0 and not result.stdout
        assert json.loads(result.stderr)["error"] == category
    else:
        assert result.returncode == 0 and not result.stderr
        assert json.loads(result.stdout)["matches"] == [ROW]


def test_timeout_no_retry(cli, monkeypatch):
    calls = []

    class Connection:
        def __init__(self, *args, **kwargs):
            calls.append(1)

        def request(self, *args, **kwargs):
            raise TimeoutError("secret-test-key")

        def close(self):
            pass

    monkeypatch.setattr(cli.http.client, "HTTPSConnection", Connection)
    with pytest.raises(cli.Failure, match="timeout"):
        cli.retrieve("https://example.test/invocations", "secret-test-key", "query", 1)
    assert calls == [1]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/path",
        "https://user:pw@example.test/path",
        "https://example.test/path#fragment",
    ],
)
def test_invalid_config_before_network(cli, url):
    with pytest.raises(cli.Failure, match="configuration"):
        cli.retrieve(url, "key", "query", 1)
