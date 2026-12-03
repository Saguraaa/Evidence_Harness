"""Standard-library, single-request client for the verified KB-01 workflow."""

import argparse
import http.client
import json
import math
import os
import sys
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

KB_ID = "0f6fa7feb8b54c758415afcecbfbee7a"
MAX_BYTES = 2 * 1024 * 1024
TEXT_FIELDS = (
    "document_name",
    "subtitle",
    "content",
    "knowledge_base_id",
    "file_id",
    "knowledge_base_type",
)


class Failure(Exception):
    """Only static categories reach stderr; never platform bodies or credentials."""


def strict_json(text):
    def reject(value):
        raise ValueError("Non-finite JSON")

    return json.loads(text, parse_constant=reject)


def parse_stream(body):
    """Read the 2026-12-03 observed workflow contract, not InvokeChat finals."""
    try:
        text = body.decode("utf-8")
        name, lines, finished = None, [], None
        for line in text.splitlines() + [""]:
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                lines.append(line[5:].removeprefix(" "))
            elif not line:
                if lines:
                    obj = strict_json("\n".join(lines))
                    if not isinstance(obj, dict) or not isinstance(obj.get("event"), str):
                        raise Failure("protocol")
                    if name is not None and name != obj["event"]:
                        raise Failure("protocol")
                    if obj["event"] == "workflow_finished":
                        if finished is not None:
                            raise Failure("protocol")
                        finished = obj["data"]
                name, lines = None, []
        if not isinstance(finished, dict):
            raise Failure("protocol")
        if finished["status"]["desc"] != "succeeded":
            raise Failure("workflow")
        rows = finished["outputs"]["user_fields"]["output_list"]
        if not isinstance(rows, list):
            raise Failure("protocol")
        matches = []
        for row in rows:
            if not isinstance(row, dict) or any(not isinstance(row.get(k), str) for k in TEXT_FIELDS):
                raise Failure("protocol")
            score = row.get("score")
            if type(score) not in (float, int) or not math.isfinite(score):
                raise Failure("protocol")
            if row["knowledge_base_id"] != KB_ID or not row["file_id"] or not row["document_name"]:
                raise Failure("protocol")
            matches.append({k: row[k] for k in (*TEXT_FIELDS, "score")})
        return {
            "status": "ok" if matches else "empty",
            "verification_status": "unverified",
            "matches": matches,
        }
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise Failure("protocol") from exc


def retrieve(url, key, query, timeout):
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.scheme not in ("http", "https")
            or (parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"))
            or not key
            or key.lower().startswith("bearer ")
            or any(ord(c) < 33 or ord(c) > 126 for c in key)
            or not query.strip()
            or not math.isfinite(timeout)
            or not 0 < timeout <= 120
        ):
            raise Failure("configuration")
    except ValueError as exc:
        raise Failure("configuration") from exc
    connection_type = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    connection = connection_type(parsed.hostname, port=port, timeout=timeout)
    deadline = monotonic() + timeout
    response = None
    try:
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        connection.request(
            "POST",
            path,
            body=json.dumps({"inputs": {"query": query}}, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "X-Hw-Agentarts-Session-Id": "erkb-" + uuid4().hex,
                "X-Invoke-Mode": "published",
            },
        )
        response = connection.getresponse()
        if response.status in (401, 403):
            raise Failure("authentication")
        if response.status != 200:
            raise Failure("http")
        if (
            response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            != "text/event-stream"
        ):
            raise Failure("protocol")
        chunks, size = [], 0
        # Keep the response socket when Connection: close detaches it from HTTPConnection.
        sock = connection.sock
        if sock is None and response.fp is not None:
            sock = response.fp.raw._sock
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise Failure("timeout")
            if sock is not None:
                sock.settimeout(remaining)
            chunk = response.read1(min(65536, MAX_BYTES + 1 - size))
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise Failure("response_too_large")
            chunks.append(chunk)
        return parse_stream(b"".join(chunks))
    except TimeoutError as exc:
        raise Failure("timeout") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise Failure("network") from exc
    finally:
        if response is not None:
            response.close()
        connection.close()


def main():
    parser = argparse.ArgumentParser(
        description="Retrieve KB-01 candidate passages; no automatic retries."
    )
    parser.add_argument("--query", required=True)
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args()
    try:
        result = retrieve(
            os.environ.get("ER_KB_WORKFLOW_URL", "").strip(),
            os.environ.get("ER_KB_WORKFLOW_API_KEY", "").strip(),
            args.query,
            args.timeout,
        )
        output = json.dumps(result, ensure_ascii=False, allow_nan=False)
        key = os.environ.get("ER_KB_WORKFLOW_API_KEY", "").strip()
        if key and key in output:
            raise Failure("unsafe_response")
        print(output)
        return 0
    except Failure as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
